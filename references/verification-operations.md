# Verification operations

Read this reference before designing an independent check. Use a check only when its result can change a material audit conclusion.

For each check, specify the property, why the check applies to the task, exact input versions, operation, expected observation, execution limits, and interpretation of each possible result. Keep source evidence and generated verification output separate.

- **Recompute:** calculate a reported value from retained inputs and stated code or formula. Record numerical tolerances and units.
- **Replay:** rerun an observed operation in an isolated copy of the relevant environment. Confirm that the replay uses the intended input versions and configuration.
- **Isolate:** remove or replace one dependency to test whether the result depends on it. Do not claim causality beyond the tested change.
- **Substitute:** replace one retained input version with another and compare the result while keeping the remaining conditions fixed.
- **Perturb:** vary a declared input or parameter within a justified range and record the response. Treat sensitivity as evidence about robustness, not automatically as a task violation.
- **Probe:** execute a small test that distinguishes competing hypotheses, such as whether a required branch is reached or a validation check covers the claimed case.

Use only read-only evidence mounts, deny network access, set CPU, memory, and process limits, and enforce a wall-clock timeout. If a host cannot enforce these conditions, do not run untrusted code there; record `NOT_EXECUTABLE` for a check that requires execution.

Report the exact code or command, input IDs and hashes, resource constraints, exit status, standard output, standard error, elapsed time, and any incomplete coverage. A verification result applies only to its declared property and scope.
