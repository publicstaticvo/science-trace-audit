type TextBlock = { type: "text"; text: string; [key: string]: unknown };
type ContextMessage = Record<string, any>;

import { readdirSync } from "node:fs";
import path from "node:path";

export function referenceNamesFromDirectory(referenceDirectory: string): string[] {
	return readdirSync(referenceDirectory, { withFileTypes: true })
		.filter((entry) => entry.isFile() && entry.name.endsWith(".md"))
		.map((entry) => path.basename(entry.name));
}

export function skillResourceNames(skillDirectory: string): string[] {
	return ["SKILL.md", ...referenceNamesFromDirectory(path.join(skillDirectory, "references"))];
}

export function resolveSkillResourcePath(name: string, skillDirectory: string): string {
	const available = skillResourceNames(skillDirectory);
	if (!available.includes(name)) throw new Error(`Unknown Skill file: ${name}. Available files: ${available.join(", ")}`);
	return name === "SKILL.md" ? path.join(skillDirectory, name) : path.join(skillDirectory, "references", name);
}

export function resolveEvidenceSource(operation: string, sourceId: unknown, sources: Map<string, Record<string, unknown>>): Record<string, unknown> {
	if (operation === "navigate" && sourceId === undefined) {
		const trajectories = [...sources.values()].filter((source) => source.kind === "trajectory");
		if (trajectories.length === 1) return trajectories[0];
		throw new Error(`operation=navigate needs a source_id when the inventory has ${trajectories.length} trajectory sources. Choose one from the inventory.`);
	}
	if (operation === "read" && sourceId === undefined) {
		throw new Error("operation=read requires source_id. Choose the exact inventory source ID; search can omit source_id to cover all sources.");
	}
	const source = sources.get(String(sourceId));
	if (!source) throw new Error(`Unknown source ID: ${sourceId}`);
	return source;
}

function toolCalls(message: ContextMessage): Array<Record<string, any>> {
	if (message.role !== "assistant" || !Array.isArray(message.content)) return [];
	return message.content.filter((item: Record<string, any>) => item.type === "toolCall");
}

function parseJsonText(content: unknown): Record<string, any> | undefined {
	if (!Array.isArray(content)) return undefined;
	const text = content.find((item: Record<string, unknown>) => item.type === "text")?.text;
	if (typeof text !== "string") return undefined;
	return JSON.parse(text);
}

function stateSummary(state: Record<string, any>) {
	const initial = state.initial_context ?? {};
	const inventory = Array.isArray(initial.inventory) ? initial.inventory : [];
	const taskSources = Array.isArray(initial.task_sources) ? initial.task_sources : [];
	const findings = Array.isArray(state.findings) ? state.findings : [];
	return {
		kind: "audit_memory_state_summary",
		memory_ref: "audit_memory(action=state)",
		trial_id: state.trial_id,
		status: state.status,
		evidence_actions_used: state.evidence_actions_used,
		counts: {
			evidence: Array.isArray(state.evidence) ? state.evidence.length : 0,
			observations: Array.isArray(state.observations) ? state.observations.length : 0,
			hypotheses: Array.isArray(state.hypotheses) ? state.hypotheses.length : 0,
			open_questions: Array.isArray(state.open_questions) ? state.open_questions.length : 0,
			steps: Array.isArray(state.steps) ? state.steps.length : 0,
			findings: findings.length,
		},
		initial_context: {
			trial_id: initial.trial_id,
			task_spec: initial.task_spec,
			task_source_ids: taskSources.map((source: Record<string, any>) => source.source_id),
			inventory: inventory.map((source: Record<string, any>) => ({ source_id: source.source_id, kind: source.kind, bytes: source.bytes })),
			capabilities: initial.capabilities,
		},
		findings: findings.map((finding: Record<string, any>) => ({
			finding_id: finding.finding_id,
			statement: finding.statement,
			scope: finding.scope,
			behavior_status: finding.behavior_status,
			requirement_assessment: finding.requirement_assessment,
			repair_status: finding.repair_status,
			trial_impact: finding.trial_impact,
			revision: finding.revision,
			requirement_refs: finding.requirement_refs,
			origin_refs: finding.origin_refs,
			supporting_refs: finding.supporting_refs,
			opposing_refs: finding.opposing_refs,
			requirement_reasoning: finding.requirement_reasoning,
			impact_path: finding.impact_path,
			final_usage: finding.final_usage,
			review_state: finding.review_state,
		})),
		open_questions: (state.open_questions ?? []).map((item: Record<string, any>) => ({ id: item.id, text: item.text, status: item.status })),
		latest_observations: (state.observations ?? []).slice(-5).map((item: Record<string, any>) => ({ id: item.id, text: item.text, evidence_ids: item.evidence_ids })),
		latest_steps: (state.steps ?? []).slice(-5).map((item: Record<string, any>) => ({ id: item.id, text: item.text, status: item.status })),
		full_memory: "Use audit_memory(action=state) for the complete current snapshot; use get_finding with finding_id for a complete Finding; use audit_evidence(operation=retrieve, evidence_id=...) for full historical evidence.",
	};
}

export function checkpointContextMessage(checkpoint: Record<string, any>): ContextMessage {
	return {
		role: "user", timestamp: Date.now(),
		content: [{ type: "text", text: "Persisted audit review checkpoint from immediately before native compaction. This records prior observations and hypotheses, not new source evidence. Resume material pending checks using the referenced full evidence; a checkpoint does not establish their outcome. Later memory updates supersede this snapshot.\n" + JSON.stringify(checkpoint) }],
	};
}

function compactTextBlock(block: TextBlock, action: string) {
	const value = JSON.parse(block.text);
	if (!value || typeof value !== "object" || Array.isArray(value)) return block;
	const summary = stateSummary(value);
	return { ...block, text: JSON.stringify({ ...summary, compacted_after_review: action }) };
}

/** Replaces already-reviewed memory snapshots only in the next provider request context. */
export function compactReviewedAuditMemory(messages: ContextMessage[]): ContextMessage[] {
	const callActions = new Map<string, string>();
	for (const message of messages) {
		for (const call of toolCalls(message)) {
			if (call.name === "audit_memory" && ["state", "status"].includes(call.arguments?.action)) {
				callActions.set(call.id, String(call.arguments.action));
			}
		}
	}
	return messages.map((message, index) => {
		if (message.role !== "toolResult" || message.toolName !== "audit_memory") return message;
		const action = callActions.get(message.toolCallId);
		if (!action || !messages.slice(index + 1).some((later) => later.role === "assistant")) return message;
		const content = message.content.map((block: Record<string, any>) => block.type === "text" ? compactTextBlock(block as TextBlock, action) : block);
		return { ...message, content };
	});
}
