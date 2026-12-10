# Current Harbor Evidence Capabilities

This reference records the implementation inspected while designing `science-trace-audit`. Recheck source files before changing these claims.

## Preparation and graph generation

For a completed Harbor Trial, `science-task-suite/scripts/validation/evaluate.py prepare` requires the task directory, Trial directory, a new output path, and an audit configuration. It reads `sci_manifest.toml`, copies `trial/agent/science`, copies native verifier outputs, stores the task instruction, imports service artifact exports, attaches `trial/agent/trajectory.json` when present, calls `grade_native`, and writes `preparation.json`. `grade_native` builds `graph.json`, creates structural and coverage checks, creates `derived/decision-slice.json`, and writes observability information.

The graph builder is in `harbor/src/harbor/science/graph/builder.py`; ATIF call nodes and attribution levels are in `harbor/src/harbor/science/graph/atif.py`; collection lifecycle and events are in `harbor/src/harbor/science/lifecycle.py`, `collection.py`, and `hooks/harbor_science_hook/audit.py`.

## Evidence MCP

`harbor/src/harbor/science/judge/evidence_server.py` exposes four tools over standard I/O:

- `list_evidence`: lists metadata for nodes authorized in the current criterion package. Pagination accepts a positive limit; the server does not impose a fixed maximum page size.
- `inspect_causal_node`: supports `metadata`, `lineage`, and `excerpt` views. The lineage view returns adjacent authorized edges; excerpt reads are bounded, and binary or compressed file checks should use restricted code.
- `execute_restricted_code`: mounts explicitly selected retained data-version nodes read-only, with network disabled, resource and time limits, and bounded standard output/error. The sandbox writes code and execution audit data under the bundle's documented derived audit directory.
- `inspect_image`: returns pixels and metadata for an authorized retained image within the implementation's size limit.

`EvidenceStore` in `harbor/src/harbor/science/judge/evidence.py` verifies retained file hashes before use and authorizes node IDs against the criterion package. Intermediate versions are selectable by node ID; the latest version is not selected implicitly by `execute_restricted_code`.

## Operations that require additional runtime support

The checked MCP server does not expose general ATIF navigation, full-text trajectory search, arbitrary process-log queries, or full-trial replay. `inspect_causal_node(view="lineage")` exposes adjacent graph edges; multi-hop tracing requires repeated targeted calls. Restricted code can inspect or calculate from read-only evidence copies, but it cannot replace files in the source Trial or rerun the original task environment.

The skill must report unsupported operations as unavailable. A future runtime may add explicit tool interfaces for bounded trajectory navigation/query, process-event queries, and isolated step replay without changing the audit policy.
