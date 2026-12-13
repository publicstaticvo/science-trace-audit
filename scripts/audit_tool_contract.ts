const FINDING_UPDATE_FIELDS = [
	"statement", "requirement_refs", "origin_refs", "behavior_status", "requirement_assessment",
	"requirement_reasoning", "repair_status", "final_usage", "trial_impact", "supporting_refs", "opposing_refs", "review_state",
] as const;

function normalizeFindingValues(values: Record<string, any>): Record<string, any> {
	const normalized = { ...values };
	const aliases: Record<string, Record<string, string>> = {
		behavior_status: { provisional: "unknown", suspected: "unknown", unconfirmed: "not_confirmed" },
		requirement_assessment: { unresolved: "ambiguous", pending: "ambiguous", applicable: "ambiguous", unclear: "ambiguous", uncertain: "ambiguous", limited_scope: "ambiguous", satisfied: "compliant", not_violated: "compliant" },
		repair_status: { unrepaired: "unresolved", not_repaired: "unresolved", not_repaired_in_verifier: "unresolved" },
		trial_impact: { potentially_disqualifying: "unknown", unresolved: "unknown", not_established: "unknown" },
	};
	for (const [field, replacements] of Object.entries(aliases)) {
		if (typeof normalized[field] === "string" && replacements[normalized[field]]) normalized[field] = replacements[normalized[field]];
	}
	return normalized;
}

export function normalizeCreateFinding(params: Record<string, any>): Record<string, any> {
	const statement = params.statement ?? params.text;
	if (typeof statement !== "string" || !statement.trim()) throw new Error("create_finding requires statement (or text with the Finding description)");
	return normalizeFindingValues({
		statement,
		...Object.fromEntries(["scope", "requirement_refs", "origin_refs", "behavior_status", "requirement_assessment", "requirement_reasoning", "repair_status", "final_usage", "trial_impact", "review_state"].filter((key) => params[key] !== undefined).map((key) => [key, params[key]])),
		supporting_refs: params.supporting_refs ?? params.supporting_evidence,
		opposing_refs: params.opposing_refs ?? params.opposing_evidence,
	});
}

export function normalizeFindingUpdate(params: Record<string, any>): { finding_id: string; changes: Record<string, any> } {
	const changes: Record<string, any> = { ...(params.changes ?? {}) };
	for (const key of FINDING_UPDATE_FIELDS) if (params[key] !== undefined) changes[key] = params[key];
	if (Object.keys(changes).length === 0) throw new Error("update_finding requires at least one supported field in changes or at the top level; use add_finding_relation for impact_path relationships");
	return { finding_id: params.finding_id, changes: normalizeFindingValues(changes) };
}
