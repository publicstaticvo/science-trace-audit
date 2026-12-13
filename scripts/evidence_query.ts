import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";

type Source = { source_id: string; path: string; sha256: string; kind?: string };
type Field = { field: string; pointer: string; text: string };
const FIELDS = new Set(["agent_message", "command", "tool_output", "file_content", "metadata"]);
const pointerKey = (key: string) => key.replaceAll("~", "~0").replaceAll("/", "~1");

export function compileSearchPattern(query: string, regex: boolean): RegExp {
	if (!regex) return new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "iu");
	const inlineFlags = query.match(/^\(\?([ims]+)\)/);
	const pattern = inlineFlags ? query.slice(inlineFlags[0].length) : query;
	const flags = new Set(["i", ...(inlineFlags?.[1] ?? "")]);
	return new RegExp(pattern, [...flags].join(""));
}

function leaves(value: unknown, pointer: string, field: string): Field[] {
    if (typeof value === "string") return [{ field, pointer, text: value }];
    if (value === null || typeof value !== "object") return [{ field, pointer, text: JSON.stringify(value) ?? "" }];
    return Object.entries(value).flatMap(([key, item]) => leaves(item, `${pointer}/${pointerKey(key)}`, field));
}

function stepFields(step: Record<string, unknown>, index: number): Field[] {
    const agent = ["agent", "assistant"].includes(String(step.source ?? step.role));
    return Object.entries(step).flatMap(([key, value]) => {
        let field = "metadata";
        if (["tool_calls", "tool_call", "command", "commands"].includes(key)) field = "command";
        else if (["observation", "observations", "tool_results", "tool_output", "tool_outputs"].includes(key)) field = "tool_output";
        else if (agent && ["message", "content", "reasoning", "analysis"].includes(key)) field = "agent_message";
        return leaves(value, `/steps/${index}/${pointerKey(key)}`, field);
    });
}

export function searchMaterials(inventory: Source[], params: Record<string, any>) {
    if (params.source_id !== undefined && params.source_ids !== undefined) throw new Error("Choose source_id or source_ids");
    const selected: string[] = params.source_ids ?? (params.source_id === undefined ? inventory.map(item => item.source_id) : [params.source_id]);
    if (!Array.isArray(selected) || !selected.length || new Set(selected).size !== selected.length) throw new Error("Source selection must be a nonempty list of unique source IDs");
    for (const id of selected) if (!inventory.some(item => item.source_id === id)) throw new Error(`Unknown source ID: ${id}`);
    const keywords: string[] = [...(params.query === undefined ? [] : [params.query]), ...(params.keywords ?? [])];
    if (!Array.isArray(keywords) || !keywords.length || keywords.some(item => typeof item !== "string" || !item.length)) throw new Error("Search requires nonempty query or keywords");
    const operator = params.operator ?? "AND";
    if (!["AND", "OR"].includes(operator)) throw new Error("operator must be AND or OR");
    const fields: string[] = params.fields ?? [...FIELDS];
    if (!Array.isArray(fields) || !fields.length || fields.some(field => !FIELDS.has(field))) throw new Error("Unknown or empty fields selection");
    const offset = params.offset ?? 0;
    const limit = params.limit ?? 20;
    if (!Number.isInteger(offset) || offset < 0 || !Number.isInteger(limit) || limit < 1) throw new Error("offset must be nonnegative and limit must be positive integers");
	const patterns = keywords.map((keyword, index) => compileSearchPattern(keyword, Boolean(params.regex) && params.query !== undefined && index === 0));
    const matches: any[] = [];
    const coverage: any[] = [];
    for (const source of inventory.filter(item => selected.includes(item.source_id))) {
        const report: any = { source_id: source.source_id, path: source.path, status: "searched", units_examined: 0, fields_examined: 0, source_truncated: false };
        coverage.push(report);
        try {
            const bytes = readFileSync(source.path);
            report.bytes = bytes.length;
            const actual = createHash("sha256").update(bytes).digest("hex");
            if (actual !== source.sha256) throw new Error(`SHA-256 mismatch: expected ${source.sha256}, observed ${actual}`);
            const raw = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
            const extension = path.extname(source.path).toLowerCase();
            let document: any;
            if (extension === ".json" || source.kind === "trajectory") document = JSON.parse(raw);
            if (extension === ".jsonl") for (const line of raw.split("\n")) if (line.trim()) JSON.parse(line);
            const isTrajectory = source.kind === "trajectory" || Array.isArray(document?.steps);
            if (isTrajectory && !Array.isArray(document?.steps)) throw new Error("Trajectory document lacks a steps array");
            const units = isTrajectory ? document.steps.map((step: any, index: number) => ({
                step_id: step.step_id, content: JSON.stringify(step, null, 2), context_locator: { path: source.path, step_id: step.step_id, json_pointer: `/steps/${index}` }, fields: stepFields(step, index),
            })) : [{ content: raw, context_locator: { path: source.path }, fields: [{ field: "file_content", pointer: "", text: raw }] }];
            for (const unit of units) {
                if (unit.step_id !== undefined && ((params.step_id !== undefined && unit.step_id !== params.step_id) || (params.start_step !== undefined && unit.step_id < params.start_step) || (params.end_step !== undefined && unit.step_id > params.end_step))) continue;
                report.units_examined += 1;
                const selectedFields: Field[] = unit.fields.filter((field: Field) => fields.includes(field.field));
                report.fields_examined += selectedFields.length;
                const found = selectedFields.map(field => ({ field, hits: patterns.map(pattern => pattern.exec(field.text)) }));
                const satisfied = patterns.map((_pattern, index) => found.some(item => item.hits[index] !== null));
                if (!(operator === "AND" ? satisfied.every(Boolean) : satisfied.some(Boolean))) continue;
                for (const { field, hits } of found) {
                    const snippets = hits.flatMap((hit, index) => {
                        if (!hit) return [];
                        const start = hit.index;
                        const end = start + hit[0].length;
                        const contextStart = Math.max(0, start - 140);
                        const contextEnd = Math.min(field.text.length, end + 140);
                        return [{ keyword: keywords[index], match: hit[0], start, end, context_start: contextStart, context_end: contextEnd,
                            line: field.text.slice(0, start).split("\n").length, text: field.text.slice(contextStart, contextEnd) }];
                    });
                    if (snippets.length) matches.push({ source_id: source.source_id, source_sha256: source.sha256, step_id: unit.step_id,
                        field: field.field, locator: { path: source.path, json_pointer: field.pointer }, context_locator: unit.context_locator,
                        snippets, content: unit.content });
                }
            }
            if (!report.fields_examined) report.status = "filtered_out";
        } catch (error) {
            report.status = "index_error";
            report.reason = error instanceof Error ? error.message : String(error);
        }
    }
    let page = matches.slice(offset, offset + limit);
    // Only the displayed page is bounded; every selected source was searched in full.
    let responseCharacters = 0;
    page = page.filter((hit, index) => {
        const { content, ...publicHit } = hit;
        responseCharacters += JSON.stringify(publicHit).length;
        return index === 0 || responseCharacters <= 30000;
    });
    const next = offset + page.length;
    return { status: coverage.some(item => item.status === "index_error") ? "PARTIAL_COVERAGE" : "COMPLETE_COVERAGE",
        query: { keywords, operator, fields, regex: Boolean(params.regex) }, scope: "AND/OR within each complete trajectory step or file",
        selected_sources: selected, unselected_sources: inventory.filter(item => !selected.includes(item.source_id)).map(item => item.source_id),
        coverage, source_truncated: false, total: matches.length, offset, limit, next_offset: next < matches.length ? next : null,
        page_limited: next < matches.length, unreturned_matches: Math.max(0, matches.length - next), matches: page,
        interpretation: "No matches describes this query over the reported coverage. Inspect index_error and filtered_out materials, and retrieve candidate evidence IDs for complete context before judging." };
}
