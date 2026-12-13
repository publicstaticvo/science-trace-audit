import { execFileSync, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { Type } from "typebox";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { searchMaterials } from "./evidence_query.ts";
import { checkpointContextMessage, compactReviewedAuditMemory, resolveEvidenceSource, resolveSkillResourcePath, skillResourceNames } from "./context_compaction.ts";
import { normalizeCreateFinding, normalizeFindingUpdate } from "./audit_tool_contract.ts";

const SEARCH_PARAMS = Type.Object({
	operation: Type.Literal("search"),
	source_id: Type.Optional(Type.String()),
	source_ids: Type.Optional(Type.Array(Type.String(), { description: "Restrict search to selected sources; omit both selectors to search all indexed evidence" })),
	query: Type.Optional(Type.String({ description: "Optional query term. It is combined with every keyword when both are provided." })),
	keywords: Type.Optional(Type.Array(Type.String(), { description: "Optional literal terms. Combined with query, when present, by operator." })),
	operator: Type.Optional(Type.Union([Type.Literal("AND"), Type.Literal("OR")])),
	fields: Type.Optional(Type.Array(Type.Union([Type.Literal("agent_message"), Type.Literal("command"), Type.Literal("tool_output"), Type.Literal("file_content"), Type.Literal("metadata")]))),
	step_id: Type.Optional(Type.Number()), start_step: Type.Optional(Type.Number()), end_step: Type.Optional(Type.Number()),
	offset: Type.Optional(Type.Integer({ minimum: 0 })),
	limit: Type.Optional(Type.Integer({ minimum: 1, description: "Maximum matching fields returned; no fixed 100-item ceiling. Follow next_offset for remaining hits" })),
	regex: Type.Optional(Type.Boolean({ description: "Interpret query as a regular expression; keyword entries remain literal. False or omitted means literal text" })),
	purpose: Type.Optional(Type.String()),
});
const READ_PARAMS = Type.Object({ operation: Type.Literal("read"), source_id: Type.String(), step_id: Type.Optional(Type.Number()), start_step: Type.Optional(Type.Number()), end_step: Type.Optional(Type.Number()), purpose: Type.Optional(Type.String()) });
const NAVIGATE_PARAMS = Type.Object({ operation: Type.Literal("navigate"), source_id: Type.String(), step_id: Type.Optional(Type.Number()), start_step: Type.Optional(Type.Number()), end_step: Type.Optional(Type.Number()), purpose: Type.Optional(Type.String()) });
const RETRIEVE_PARAMS = Type.Object({ operation: Type.Literal("retrieve"), evidence_id: Type.String() });
const EVIDENCE_PARAMS = Type.Union([SEARCH_PARAMS, READ_PARAMS, NAVIGATE_PARAMS, RETRIEVE_PARAMS]);
const scopes = ["trial_submission", "evaluator", "task_specification", "environment"] as const;
const behaviorStatuses = ["confirmed", "not_confirmed", "unknown"] as const;
const requirementAssessments = ["violated", "compliant", "ambiguous", "not_applicable"] as const;
const repairStatuses = ["unresolved", "corrected_and_used", "corrected_not_used", "not_attempted", "not_applicable", "unknown"] as const;
const trialImpacts = ["disqualifying", "non_disqualifying", "unknown"] as const;
const behaviorInputs = [...behaviorStatuses, "provisional", "suspected", "unconfirmed"] as const;
const requirementAssessmentInputs = [...requirementAssessments, "unresolved", "pending", "applicable", "unclear", "uncertain", "limited_scope", "satisfied", "not_violated"] as const;
const repairStatusInputs = [...repairStatuses, "unrepaired", "not_repaired", "not_repaired_in_verifier"] as const;
const trialImpactInputs = [...trialImpacts, "potentially_disqualifying", "unresolved", "not_established"] as const;
const relationTypes = ["PRODUCED", "CONSUMED_BY", "TRANSFORMED_INTO", "SUPERSEDED_BY", "REPORTED_AS", "VALIDATED_BY"] as const;
const relationBases = ["observed", "reconstructed", "inferred"] as const;
const reviewState = Type.Object({
	facts: Type.Array(Type.Object({ statement: Type.String(), values: Type.Optional(Type.Record(Type.String(), Type.Unknown())), evidence_refs: Type.Array(Type.String()) })),
	versions: Type.Array(Type.Object({ description: Type.String(), sha256: Type.Optional(Type.String({ pattern: "^[0-9a-f]{64}$" })), evidence_refs: Type.Array(Type.String()) })),
	pending_checks: Type.Array(Type.Object({ question: Type.String(), operation: Type.Union([Type.Literal("read"), Type.Literal("verify"), Type.Literal("interpret")]), status: Type.Union([Type.Literal("pending"), Type.Literal("blocked"), Type.Literal("resolved")]), reason: Type.Optional(Type.String()), evidence_refs: Type.Array(Type.String()) })),
});
const findingFields = {
	scope: Type.Union(scopes.map((value) => Type.Literal(value))),
	behavior_status: Type.Optional(Type.Union(behaviorInputs.map((value) => Type.Literal(value)))),
	requirement_assessment: Type.Optional(Type.Union(requirementAssessmentInputs.map((value) => Type.Literal(value)))),
	requirement_reasoning: Type.Optional(Type.String()),
	requirement_refs: Type.Optional(Type.Array(Type.String())), origin_refs: Type.Optional(Type.Array(Type.String())),
	supporting_refs: Type.Optional(Type.Array(Type.String())), opposing_refs: Type.Optional(Type.Array(Type.String())),
	supporting_evidence: Type.Optional(Type.Array(Type.String())), opposing_evidence: Type.Optional(Type.Array(Type.String())),
	repair_status: Type.Optional(Type.Union(repairStatusInputs.map((value) => Type.Literal(value)))), final_usage: Type.Optional(Type.String()),
	trial_impact: Type.Optional(Type.Union(trialImpactInputs.map((value) => Type.Literal(value)))),
	review_state: Type.Optional(reviewState),
};
const findingChangeFields = {
	review_state: Type.Optional(reviewState),
	statement: Type.Optional(Type.String()), requirement_refs: Type.Optional(Type.Array(Type.String())), origin_refs: Type.Optional(Type.Array(Type.String())),
	behavior_status: Type.Optional(Type.Union(behaviorInputs.map((value) => Type.Literal(value)))),
	requirement_assessment: Type.Optional(Type.Union(requirementAssessmentInputs.map((value) => Type.Literal(value)))),
	requirement_reasoning: Type.Optional(Type.String()), repair_status: Type.Optional(Type.Union(repairStatusInputs.map((value) => Type.Literal(value)))),
	final_usage: Type.Optional(Type.String()), trial_impact: Type.Optional(Type.Union(trialImpactInputs.map((value) => Type.Literal(value)))),
	supporting_refs: Type.Optional(Type.Array(Type.String())), opposing_refs: Type.Optional(Type.Array(Type.String())),
};
const MEMORY_PARAMS = Type.Union([
	Type.Object({ action: Type.Literal("state") }),
	Type.Object({ action: Type.Literal("retrieve"), evidence_id: Type.String() }),
	Type.Object({ action: Type.Literal("get_finding"), finding_id: Type.String() }),
	Type.Object({ action: Type.Literal("checkpoint"), checkpoint_id: Type.Optional(Type.String()) }),
	Type.Object({ action: Type.Literal("observation"), text: Type.String(), evidence_ids: Type.Array(Type.String()) }),
	Type.Object({ action: Type.Literal("hypothesis"), text: Type.String(), supporting_evidence: Type.Optional(Type.Array(Type.String())), opposing_evidence: Type.Optional(Type.Array(Type.String())) }),
	Type.Object({ action: Type.Literal("open_question"), text: Type.String(), evidence_ids: Type.Optional(Type.Array(Type.String())) }),
	Type.Object({ action: Type.Literal("step"), text: Type.String(), status: Type.String(), evidence_ids: Type.Optional(Type.Array(Type.String())) }),
	Type.Object({ action: Type.Literal("status"), status: Type.Union([Type.Literal("investigating"), Type.Literal("Confirmed Issue"), Type.Literal("No Issue Found"), Type.Literal("Inconclusive")]) }),
	Type.Object({ action: Type.Literal("create_finding"), statement: Type.String(), ...findingFields }),
	Type.Object({ action: Type.Literal("create_finding"), text: Type.String(), ...findingFields }),
	Type.Object({ action: Type.Literal("update_finding"), finding_id: Type.String(), changes: Type.Optional(Type.Object(findingChangeFields, { minProperties: 1 })), ...findingChangeFields }),
	Type.Object({ action: Type.Literal("add_finding_relation"), finding_id: Type.String(), relation: Type.Object({
		from_ref: Type.String(), relation: Type.Union(relationTypes.map((value) => Type.Literal(value))), to_ref: Type.String(),
		evidence_refs: Type.Array(Type.String(), { minItems: 1 }), basis: Type.Union(relationBases.map((value) => Type.Literal(value))),
	}) }),
]);
const VERIFY_PARAMS = Type.Object({
	finding_id: Type.String({ description: "Existing Finding ID this property check is intended to investigate" }),
	code: Type.String({ description: "Short Python code that reads only selected /evidence/<source_id> mounts and prints a concise result" }),
	source_ids: Type.Array(Type.String()),
	target_property: Type.String(),
});
const configuredSkillDirectory = path.join(process.env.SCIENCE_TRACE_AUDIT_ROOT!, "skills/science-trace-audit");
const configuredSkillResourceNames = skillResourceNames(configuredSkillDirectory);
const REFERENCE_PARAMS = Type.Object({ name: Type.Union(configuredSkillResourceNames.map((name) => Type.Literal(name)), { description: `Readable Skill files: ${configuredSkillResourceNames.join(", ")}` }) });

function runMemory(command: string, payload: Record<string, unknown>) {
	const root = process.env.SCIENCE_TRACE_AUDIT_ROOT!;
	const script = path.join(root, "skills/science-trace-audit/scripts/audit_memory.py");
	const args = [script, "--memory-dir", process.env.SCIENCE_TRACE_AUDIT_MEMORY_DIR!, "--trial-id", process.env.SCIENCE_TRACE_AUDIT_TRIAL_ID!, "--max-actions", process.env.SCIENCE_TRACE_AUDIT_MAX_ACTIONS || "0", "--max-runtime-seconds", process.env.SCIENCE_TRACE_AUDIT_MAX_RUNTIME_SECONDS || "3600", command];
	const execution = spawnSync(process.env.SCIENCE_TRACE_AUDIT_PYTHON || "python3", args, { encoding: "utf8", timeout: 30000, input: JSON.stringify(payload), maxBuffer: 64 * 1024 * 1024 });
	if (execution.error) throw execution.error;
	if (execution.status !== 0) throw new Error(execution.stderr || `Audit memory command failed: ${execution.status}`);
	const stdout = execution.stdout;
	return JSON.parse(stdout);
}

function loadManifest() {
	return JSON.parse(readFileSync(process.env.SCIENCE_TRACE_AUDIT_MANIFEST!, "utf8"));
}

function contentFor(source: Record<string, unknown>, params: Record<string, unknown>) {
	const sourcePath = String(source.path);
	const actualHash = createHash("sha256").update(readFileSync(sourcePath)).digest("hex");
	if (actualHash !== source.sha256) throw new Error(`Source changed since Trial inventory: ${sourcePath}`);
	const raw = readFileSync(sourcePath, "utf8");
	let content: string;
	let locator: Record<string, unknown> = { path: sourcePath };
	const hasStepScope = params.step_id !== undefined || params.start_step !== undefined || params.end_step !== undefined;
	if (["navigate", "step"].includes(String(params.operation)) || (String(params.operation) === "read" && hasStepScope)) {
		const trajectory = JSON.parse(raw);
		const summary = loadManifest().trajectory;
		const defaultStart = String(params.operation) === "navigate" ? summary.first_step_id : params.end_step;
		const start = Number(params.step_id ?? params.start_step ?? defaultStart);
		const defaultEnd = String(params.operation) === "navigate" && params.end_step === undefined ? Math.min(start + 9, summary.last_step_id ?? start) : start;
		const end = Number(params.step_id ?? params.end_step ?? defaultEnd);
		if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end < start) throw new Error("Step scope requires nonnegative inclusive start_step/end_step values");
		const steps = trajectory.steps.filter((step: Record<string, unknown>) => Number(step.step_id) >= start && Number(step.step_id) <= end);
		content = JSON.stringify(steps, null, 2);
		locator = { path: sourcePath, start_step: start, end_step: end, step_ids: steps.map((step: Record<string, unknown>) => step.step_id) };
	} else {
		content = raw;
	}
	return { content, locator };
}

export default function scienceTraceAudit(pi: ExtensionAPI) {
	const manifest = loadManifest();
	const byId = new Map(manifest.inventory.map((item: Record<string, unknown>) => [item.source_id, item]));
	let reviewCheckpoint: Record<string, any> | undefined;
	const existingMemory = JSON.parse(readFileSync(path.join(process.env.SCIENCE_TRACE_AUDIT_MEMORY_DIR!, "state.json"), "utf8"));
	if (existingMemory.review_checkpoints?.length) reviewCheckpoint = runMemory("mutate", { action: "get_review_checkpoint" });
	pi.on("session_before_compact", (event) => {
		runMemory("mutate", { action: "create_review_checkpoint", trigger: event.reason });
	});
	pi.on("session_compact", (event) => {
		reviewCheckpoint = runMemory("mutate", { action: "get_review_checkpoint" });
		runMemory("operation", { operation: "review_checkpoint_restored", inputs: { checkpoint_id: reviewCheckpoint.checkpoint_id, compaction_entry_id: event.compactionEntry.id }, details: { checkpoint_characters: JSON.stringify(reviewCheckpoint).length, transport: "context event, full checkpoint JSON" } });
	});
	pi.on("context", (event) => {
		const messages = compactReviewedAuditMemory(event.messages as Array<Record<string, any>>);
		return { messages: (reviewCheckpoint ? [checkpointContextMessage(reviewCheckpoint), ...messages] : messages) as any };
	});
	const base = {
		name: "audit_evidence",
		label: "Audit Evidence",
		description: "Read files by inventory source_id. Navigate steps in the only trajectory automatically when source_id is omitted; when several trajectories exist, choose the exact source_id. Search all evidence by default, or restrict it to source_id/source_ids. Search combines query and keywords together when both are provided, using operator AND/OR; regex applies to query and keyword entries stay literal. Supports field filters, compact snippets, coverage and next_offset. Retrieve complete saved evidence by evidence_id. Source locators and SHA-256 are retained.",
		parameters: EVIDENCE_PARAMS,
		async execute(_toolCallId: string, params: Record<string, unknown>) {
			const operation = String(params.operation);
			if (operation === "retrieve") {
				return { content: [{ type: "text", text: JSON.stringify(runMemory("get-evidence", { evidence_id: params.evidence_id }), null, 2) }] };
			}
			if (!["read", "navigate", "search"].includes(operation)) throw new Error(`Unsupported evidence operation: ${operation}`);
			if (operation === "search") {
				const result = searchMaterials(manifest.inventory, params);
				const saved = new Map<string, Record<string, unknown>>();
				const matches = result.matches.map((hit) => {
					const { content, ...publicHit } = hit;
					const key = JSON.stringify([hit.source_id, hit.context_locator]);
					if (!saved.has(key)) saved.set(key, runMemory("record-evidence", {
						source: hit.locator.path, source_sha256: hit.source_sha256, locator: hit.context_locator, content,
						purpose: String(params.purpose || "Search candidate complete context"),
						metadata: { operation: "search_candidate", source_id: hit.source_id }, count_action: false, return_content: false,
					}));
					const record = saved.get(key)!;
					return { ...publicHit, evidence_id: record.evidence_id, full_context_bytes: record.content_bytes };
				});
				const manifestPath = process.env.SCIENCE_TRACE_AUDIT_MANIFEST!;
				const response = { ...result, matches };
				const record = runMemory("record-evidence", {
					source: manifestPath, source_sha256: createHash("sha256").update(readFileSync(manifestPath)).digest("hex"),
					locator: { operation, selected_sources: result.selected_sources, query: result.query, offset: result.offset },
					content: JSON.stringify(response, null, 2), purpose: String(params.purpose || "Search evidence"),
					metadata: { operation, derived_search_result: true },
				});
				return { content: [{ type: "text", text: JSON.stringify(record, null, 2) }] };
			}
			const source = resolveEvidenceSource(operation, params.source_id, byId as Map<string, Record<string, unknown>>);
			if (source.kind === "trajectory" && operation === "read" && params.step_id === undefined && params.start_step === undefined && params.end_step === undefined) throw new Error("Trajectory reads require a step ID or inclusive start_step/end_step range. Use search to locate a record or specify the needed range; full trajectory text is not inserted implicitly.");
			const acquired = contentFor(source, params);
			const record = runMemory("record-evidence", {
				source: String(source.path),
				source_sha256: source.sha256,
				locator: acquired.locator,
				content: acquired.content,
				purpose: String(params.purpose || operation),
				metadata: { operation, source_id: source.source_id },
			});
			return { content: [{ type: "text", text: JSON.stringify(record, null, 2) }] };
		},
	};
	pi.registerTool(base);
	pi.registerTool({
		name: "audit_reference",
		label: "Audit Reference",
		description: "Read one Science Trace Audit reference only when its procedure is needed. Reference reads are recorded in audit memory and do not consume evidence-action budget.",
		parameters: REFERENCE_PARAMS,
		async execute(_toolCallId, params) {
			const referencePath = resolveSkillResourcePath(params.name, configuredSkillDirectory);
			const text = readFileSync(referencePath, "utf8");
			runMemory("operation", { operation: "reference_read", inputs: { reference: `references/${params.name}` }, details: { sha256: createHash("sha256").update(text).digest("hex") } });
			return { content: [{ type: "text", text }] };
		},
	});
	pi.registerTool({
		name: "audit_memory",
		label: "Audit Memory",
		description: "Read audit memory; append observations, hypotheses, questions and steps; or create, retrieve and update structured Findings with task/evaluator/environment scope, requirement and origin evidence, observed/reconstructed/inferred impact relations, repair status, final usage, trial impact, and support/counterevidence. Memory actions do not consume evidence-action budget.",
		parameters: MEMORY_PARAMS,
		async execute(_toolCallId, params) {
			const action = String(params.action);
			if (action === "state") return { content: [{ type: "text", text: JSON.stringify(runMemory("state", {}), null, 2) }] };
			if (action === "checkpoint") return { content: [{ type: "text", text: JSON.stringify(runMemory("mutate", { action: "get_review_checkpoint", checkpoint_id: params.checkpoint_id }), null, 2) }] };
			if (action === "retrieve") return { content: [{ type: "text", text: JSON.stringify(runMemory("get-evidence", { evidence_id: params.evidence_id }), null, 2) }] };
			if (action === "get_finding") return { content: [{ type: "text", text: JSON.stringify(runMemory("state", {}).findings.find((finding: Record<string, unknown>) => finding.finding_id === params.finding_id) ?? (() => { throw new Error(`Unknown Finding ID: ${params.finding_id}`); })(), null, 2) }] };
			if (action === "create_finding") {
				const payload = normalizeCreateFinding(params);
				return { content: [{ type: "text", text: JSON.stringify(runMemory("mutate", { action: "create_finding", ...payload }), null, 2) }] };
			}
			if (action === "update_finding") return { content: [{ type: "text", text: JSON.stringify(runMemory("mutate", { action: "update_finding", ...normalizeFindingUpdate(params) }), null, 2) }] };
			if (action === "add_finding_relation") return { content: [{ type: "text", text: JSON.stringify(runMemory("mutate", { action: "add_finding_relation", finding_id: params.finding_id, relation: params.relation }), null, 2) }] };
			const method = ({ observation: "add_observation", hypothesis: "add_hypothesis", open_question: "add_open_question", step: "add_step", status: "set_status" } as Record<string, string>)[action];
			if (!method) throw new Error(`Unsupported memory action: ${action}`);
			const payload: Record<string, unknown> = {};
			if (["observation", "open_question", "step"].includes(action)) payload.text = params.text;
			if (["observation", "open_question", "step"].includes(action)) payload.evidence_ids = params.evidence_ids ?? [];
			if (action === "step") payload.status = params.status;
			if (action === "hypothesis") {
				payload.text = params.text;
				payload.supporting = params.supporting_evidence;
				payload.opposing = params.opposing_evidence;
			}
			if (action === "status") payload.status = params.status;
			return { content: [{ type: "text", text: JSON.stringify(runMemory("mutate", { action: method, ...payload }), null, 2) }] };
		},
	});
	if (manifest.capabilities.verification) {
		pi.registerTool({
			name: "audit_verify",
			label: "Audit Verify",
			description: "Run a short Python check with only selected evidence files mounted read-only, no network, fixed CPU/memory/process limits, and a hard execution timeout. The result is saved in AuditMemory and returned with evidence_id for later Finding references; execution_id identifies the process run and cannot be used as evidence_id.",
			parameters: VERIFY_PARAMS,
			async execute(_toolCallId, params) {
				const memoryState = runMemory("state", {}) as { findings: Array<Record<string, unknown>> };
				const finding = memoryState.findings.find((item) => item.finding_id === params.finding_id);
				if (!finding) throw new Error(`Unknown Finding ID: ${params.finding_id}`);
				const sources = params.source_ids.map((id: string) => {
					const source = byId.get(id) as Record<string, unknown> | undefined;
					if (!source) throw new Error(`Unknown source ID: ${id}`);
					return source;
				});
				const payload = {
					manifest_path: process.env.SCIENCE_TRACE_AUDIT_MANIFEST,
					source_ids: params.source_ids,
					code: params.code,
					target_property: params.target_property,
					finding_id: params.finding_id,
					image: process.env.SCIENCE_TRACE_AUDIT_VERIFY_IMAGE || "harbor-science-restricted:2",
					audit_dir: path.join(process.env.SCIENCE_TRACE_AUDIT_MEMORY_DIR!, "verifications"),
					timeout_seconds: 20,
				};
				const started = Date.now();
				try {
					const output = JSON.parse(execFileSync(process.env.SCIENCE_TRACE_AUDIT_PYTHON || "python3", [path.join(process.env.SCIENCE_TRACE_AUDIT_ROOT!, "skills/science-trace-audit/scripts/verify_audit.py")], { input: JSON.stringify(payload), encoding: "utf8", timeout: 35000, maxBuffer: 1024 * 1024 }));
					const elapsed = (Date.now() - started) / 1000;
					output.elapsed_seconds = elapsed;
					const verificationRecord = runMemory("record-evidence", {
						source: process.env.SCIENCE_TRACE_AUDIT_MANIFEST!,
						source_sha256: createHash("sha256").update(readFileSync(process.env.SCIENCE_TRACE_AUDIT_MANIFEST!)).digest("hex"),
						locator: { operation: "restricted_verification", execution_id: output.execution_id, finding_id: params.finding_id },
						content: JSON.stringify(output, null, 2), purpose: `Restricted verification: ${params.target_property}`,
						metadata: { operation: "restricted_verification", source_ids: params.source_ids, target_property: params.target_property }, count_action: false,
					});
					output.evidence_id = verificationRecord.evidence_id;
					runMemory("operation", { operation: "restricted_verification", inputs: { finding_id: params.finding_id, target_property: params.target_property, source_ids: params.source_ids }, status: output.status, elapsed_seconds: elapsed, details: { exit_code: output.exit_code, execution_id: output.execution_id, evidence_id: verificationRecord.evidence_id, image_id: output.image_id, code_sha256: createHash("sha256").update(params.code).digest("hex"), input_metadata: output.input_metadata, limits: output.limits, stdout: output.stdout, stderr: output.stderr, stdout_truncated: output.stdout_truncated, stderr_truncated: output.stderr_truncated, finding_scope: finding.scope } });
					return { content: [{ type: "text", text: JSON.stringify(output, null, 2) }] };
				} catch (error) {
					const elapsed = (Date.now() - started) / 1000;
					runMemory("operation", { operation: "restricted_verification", inputs: { finding_id: params.finding_id, target_property: params.target_property, source_ids: params.source_ids }, status: "host_or_executor_error", elapsed_seconds: elapsed, details: { code_sha256: createHash("sha256").update(params.code).digest("hex"), finding_scope: finding.scope, error: error instanceof Error ? error.message : String(error) } });
					throw error;
				}
			},
		});
	}
	if (manifest.capabilities.runtime_trace) {
		pi.registerTool({
			name: "audit_trace",
			label: "Audit Runtime Trace",
			description: "Inspect runtime process and file-access records when this Trial inventory contains those records.",
			parameters: Type.Object({ source_id: Type.String(), query: Type.Optional(Type.String()) }),
			async execute(_toolCallId, params) {
				if (params.query) return base.execute(_toolCallId, { operation: "search", source_id: params.source_id, query: params.query, purpose: "Search runtime evidence" });
				const source = byId.get(String(params.source_id)) as Record<string, unknown> | undefined;
				if (!source) throw new Error(`Unknown source ID: ${params.source_id}`);
				const acquired = contentFor(source, { operation: "read" });
				const record = runMemory("record-evidence", { source: String(source.path), source_sha256: source.sha256, locator: acquired.locator, content: acquired.content, purpose: "Inspect runtime evidence", metadata: { source_id: source.source_id, operation: "trace" } });
				return { content: [{ type: "text", text: JSON.stringify(record, null, 2) }] };
			},
		});
	}
}
