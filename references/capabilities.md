# Evidence capability limits

Use this reference when the audit decision depends on what the active host or evidence bundle can establish.

ATIF supports inspection of recorded user and assistant messages, tool calls, tool results, timestamps when present, and final metrics. ATIF alone does not establish that a command actually ran in the intended environment, which process read a file, which file version a calculation consumed, or whether an unrecorded event occurred.

Runtime process and file-event records can establish observed process activity and file access only for the channels and periods they captured. Preserve exact versus approximate attribution, missing events, dropped records, unfinished writes, and background processes. Missing coverage makes an absence claim unresolved.

Retained artifact versions and hashes can distinguish specific file contents. A current file without prior versions cannot establish what an earlier computation read. A task verifier establishes only the properties and scope it actually tests.

Structured provenance records can support source-to-execution and execution-to-artifact checks when the records contain those links. A link indicates observed association; it does not establish scientific correctness or explain how information changed an Agent's reasoning.

Before a conclusion depends on unavailable evidence, record the absent source or capability, the question it would resolve, and whether the missing evidence changes the final status. Keep unsupported assumptions out of the report.
