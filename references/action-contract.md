# Evidence and memory interface

This reference is for adapting the audit procedure to a host that supplies structured audit tools. The main Skill remains valid without these tools.

## Evidence reads

The unified `audit_evidence` interface supports `read`, `navigate`, `search`, and `retrieve`. Reads and navigation use `source_id`; `navigate` selects inclusive ATIF step IDs. A read returns a stable evidence ID, exact source locator, source SHA-256, content SHA-256, and complete acquired content. `retrieve` returns the complete saved record for an evidence ID without repeating the source read.

### Search

Omit both source selectors to search all inventoried evidence, including trajectory steps, verifier logs, generic JSON files, and text files. Restrict scope with `source_id` or a `source_ids` array. Supply a literal `query`, or `keywords` combined by `operator="AND"` or `"OR"`. AND requires all keywords somewhere in the selected fields of one complete step or file. Matching is case-insensitive. `fields` accepts `agent_message`, `command`, `tool_output`, `file_content`, and `metadata`; generic files use `file_content`. `regex=true` remains available for a single query.

Examples: `{"operation":"search","keywords":["c.7231dup","2411"],"operator":"AND","fields":["tool_output"]}`; `{"operation":"search","source_ids":["trajectory","verifier/ctrf.json"],"keywords":["failed","error"],"operator":"OR"}`. Use source IDs from the current inventory.

Each hit supplies source ID and SHA-256, step ID or file location, field, JSON Pointer where applicable, exact matched text and surrounding context, character offsets and line number within that field, and an `evidence_id`. Retrieve that ID to obtain the complete original step or file. Search candidates are persisted in full; they do not consume additional actions beyond the single search operation. Search summaries alone are discovery aids. Read sufficient original context before issuing a finding.

`coverage` reports each selected material's examined units, fields and bytes, or its explicit indexing error. `filtered_out` identifies sources with no selected fields. Source files are searched in full. The displayed results use `limit` and a response-size budget, with `next_offset`, `total`, `page_limited`, and `unreturned_matches` reporting remaining hits. No fixed 100-item limit applies. Follow pagination when needed. Inspect `PARTIAL_COVERAGE`, indexing errors and field selection before interpreting a query without hits.

Runtime events are exposed only when the Trial inventory contains supported runtime records. A host may expose a separate runtime operation in that case. Do not request runtime inspection for ATIF-only material.

## Audit Memory

Read a named Skill reference through `audit_reference` only when the procedure is needed. Reference reads are operational records and do not consume evidence-action budget. Memory operations are independent of evidence reads and do not consume evidence-action budget. The memory record contains:

- append-only `events.jsonl` with ordered operation and state-change events;
- current `state.json` snapshot;
- complete evidence records stored by stable evidence ID;
- operations, observations, hypotheses with supporting and opposing evidence IDs, open questions, investigation steps, and final status.

Use memory retrieval to recover full prior evidence. Do not replace the original evidence with a summary. Summaries are navigation aids only.

## Dynamic capability exposure

The Trial adapter reports the available sources and capabilities at session start. The host should expose only operations supported by those materials. Verification tools require a real execution facility that enforces read-only evidence mounts, network denial, CPU and memory limits, process limits, and a wall-clock timeout. If the facility is missing, omit the tool and record verification as `NOT_EXECUTABLE` when relevant. Runtime inspection is available only when process or file-event records exist.

## Accounting

Count each new source inspection, search, navigation, runtime read, or verification as an evidence investigation action. Do not count memory state reads, evidence-ID retrieval, or memory updates. Reject an evidence action after the configured limit. The host must enforce the total session timeout and verification timeout at process level; a prompt-only limit does not count as enforcement.
