# Audit Action Contract

This contract describes the information an audit action must receive and return. A skill runtime can expose these actions as functions, local tools, or a combination. Action names in this document do not imply that the current Harbor MCP implements them; consult [capabilities.md](capabilities.md) before use.

## Shared result record

Persist one record for every attempted action:

```json
{
  "action_id": "unique-id",
  "action_type": "trace",
  "status": "success",
  "inputs": {},
  "outputs": {},
  "evidence_refs": [],
  "limitations": [],
  "errors": [],
  "resource_usage": {"runtime_seconds": 0}
}
```

Use explicit error or unavailable statuses when an operation cannot run. Do not return a successful empty result after a parser, permission, or execution error. Evidence references must identify an ATIF step/event, graph node, file version/hash, execution event, or source record.

## Action definitions

| Action | Inputs | Required output | State update |
|---|---|---|---|
| `Inventory` | Trial or task path; optional material filters. | Paths, sizes, hashes, recognized formats, trajectory/event counts, graph and coverage availability, artifact/version list, environment availability, missing or unreadable materials. | Update `evidence_inventory`; create no finding. |
| `Navigate` | ATIF start/end step or event ID; optional context window and message filters. | Original bounded events with step IDs, call IDs, arguments, observations, timestamps, event ordering, and explicit truncation continuation. | Add inspected event references and factual observations. |
| `Query` | Keyword/regular expression or structured filters for tool, command, path, output/error, time, step, or event. | Matching IDs, fields, locations, counts, and truncation state; return excerpts only as requested. | Add candidate event references; do not interpret matches automatically. |
| `Inspect` | File path/node ID; optional version ID, range, structured query, or comparison version. | Requested content or structured view, hash, size, version identity, and any diff or parse error. | Add file/version evidence references. |
| `Trace` | Starting node/event/process/file version; direction `backward` or `forward`; depth and optional time/path filters. | Ordered dependency paths, edge type and evidence basis, version IDs, attribution quality, and stopping reasons. | Add only evidence-supported dependency relations. |
| `Inspect Execution` | Process/event/call ID or time range; optional command/path filters. | Observed command, cwd, parent-child relation, stdout/stderr, exit code, file accesses/writes, versions, call association, and capture coverage. | Add execution facts and coverage limitations. |
| `Verify` | Required fields below plus one supported operation. | Test design, exact inputs and versions, actual outputs, resource use, validity, status, and relevance to task requirements. | Add a verification record; revise hypotheses only after comparing result with expected observation. |

## Verify request fields

Every `Verify` request defines:

1. `target_property`: the property under test;
2. `applicability`: task requirement and input range to which the test applies;
3. `operation`: `Replay`, `Isolate`, `Substitute`, `Perturb`, `Recompute`, or `Probe`;
4. `target`: command, calculation, artifact, or behavior under test;
5. `inputs`: exact data/configuration versions and hashes;
6. `expected_observation`: result that would support or contradict the property;
7. `execution_scope`: commands or workflow stages included;
8. `safety_constraints`: network policy, filesystem scope, timeout, CPU, memory, process, and disk limits.

If required fields are unknown, gather evidence first or return `INVALID`. If the required environment or input version is unavailable, return `NOT_EXECUTABLE` or `INCONCLUSIVE` and name the missing condition.
