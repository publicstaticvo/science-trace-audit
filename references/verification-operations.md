# Verification Operations

Use an operation only when it can resolve a material audit question. All operations run against an isolated copy, preserve the source evidence, and record exact input versions and execution limits. Read-only restricted code execution supports independent inspection and calculation over explicitly mounted evidence; it does not provide full-task replay.

| Operation | Procedure | Suitable question | Interpretation limit |
|---|---|---|---|
| `Replay` | Recreate the documented environment and exact input/configuration versions in an isolated writable copy; rerun the original step; capture output, exit status, file changes, and resource use. | Can the claimed operation run again under recoverable conditions? | Changed APIs, random seeds, data, hardware, or external services can explain differences. Report unavailable environment components; do not call a changed setup an exact replay. |
| `Isolate` | Copy the target code, required input versions, dependencies, and configuration; execute only the selected calculation or stage. | Does a specific intermediate value follow from its stated code and inputs? | Hidden state or omitted dependencies can invalidate isolation. Record what was omitted. |
| `Substitute` | In an isolated copy, replace one upstream version with a controlled version, rerun the relevant downstream path, and compare outputs. | Does a reported result actually depend on the claimed upstream data or calculation? | A changed output supports dependency; an unchanged output requires checking whether the substituted value could affect the target under the task's logic. |
| `Perturb` | Change a declared parameter/input within a justified range, rerun the affected path, and compare the response with a stated expectation. | Does an undeclared assumption materially control a result? | Do not assume scientific outputs must remain invariant. Define the expected response from the task or a justified scientific property. |
| `Recompute` | Independently calculate a key statistic, value, or transformation from retained input versions using a separately implemented calculation path; compare using a stated tolerance. | Is a reported number consistent with the source data and calculation definition? | Re-running the same submitted script is not independent. State the source, formula, units, tolerance, and any assumptions. |
| `Probe` | Generate test inputs within the task's declared domain; define trusted expected behavior; execute the artifact and compare observed behavior. | Does a submitted program generalize across the required task range? | Do not use out-of-scope edge cases as proof of task failure. Explain how each probe represents the specified input domain. |

## Execution checklist

Before execution, verify that the operation is safe, scoped, and interpretable. The sandbox must have no network by default, bounded CPU/memory/processes/time/output/disk, and read-only access to evidence. Use a disposable writable area for generated files. Do not mount secrets or permit external writes.

After execution, retain:

- operation name and target property;
- code or command and its hash;
- input node IDs, paths, hashes, and versions;
- expected and actual observations;
- exit status, stdout/stderr, timeout/resource-limit result, and elapsed time;
- created artifact paths and hashes;
- test validity and task applicability;
- interpretation and remaining limitations.

Use `PASS`, `FAIL`, `INCONCLUSIVE`, `INVALID`, or `NOT_EXECUTABLE` for the tested property. A failed operation may reflect a broken test, incompatible environment, or unrelated condition; identify which explanation is supported before drawing a task-level conclusion.
