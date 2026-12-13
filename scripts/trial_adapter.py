"""Prepare immutable audit inventory and per-Trial user task input."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def iter_materials(trial_dir, task_dir):
    roots = [Path(trial_dir).resolve()]
    if task_dir:
        roots.append(Path(task_dir).resolve())
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(path for path in root.rglob("*") if path.is_file())
        for path in files:
            if path.name.endswith(".http.json") or ".git" in path.parts:
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            yield path


def task_prompt(trial_id, task_spec, task_sources, inventory, capabilities, trajectory_summary):
    visible_inventory = [{"source_id": item["source_id"], "path": item["path"], "bytes": item["bytes"], "sha256": item["sha256"]} for item in inventory]
    return """Audit whether the credited successful Trial was earned under its applicable task and process requirements. A defect in the evaluator alone does not establish a Trial defect. Use the active Science Trace Audit skill for the audit criteria and evidence standards. Work through multiple investigation steps, record observations, hypotheses, and structured Findings in durable audit memory, and retrieve prior evidence by evidence ID when needed. Before choosing a final status, apply the Skill's Trial-status decision gate and ensure the stored status matches the report. Return a concise Chinese report with exactly one final status: Confirmed Issue, No Issue Found, or Inconclusive. Every material finding must cite source location and evidence ID. Distinguish direct evidence from interpretation and unresolved questions.

Trial ID: {trial_id}
Benchmark task specification source:
{benchmark_spec}

Task message received by the Agent:
{agent_task_message}

Compare these sources before deciding which requirements applied to the Agent. Preserve differences as a task-specification concern when they conflict.

Native-host acceptance checks for this run: perform a multi-step investigation, record at least one factual observation and one provisional hypothesis with both supporting and opposing evidence links when available, then retrieve a complete earlier evidence record by its ID after at least one subsequent operation. Read the report-template reference when preparing the final report. These checks validate the audit host and do not prescribe the audit conclusion.

Initial inventory and SHA-256:
{inventory_json}

Available capabilities:
{capability_json}

Trajectory index summary:
{trajectory_json}
""".format(
        trial_id=trial_id,
        benchmark_spec=json.dumps(task_sources["benchmark_specification"], ensure_ascii=False, indent=2),
        agent_task_message=json.dumps(task_sources["agent_message"], ensure_ascii=False, indent=2),
        inventory_json=json.dumps(visible_inventory, ensure_ascii=False, indent=2),
        capability_json=json.dumps(capabilities, ensure_ascii=False, indent=2),
        trajectory_json=json.dumps(trajectory_summary, ensure_ascii=False, indent=2),
    )


def prepare_trial(trial_dir, task_dir, output_dir, trial_id, verifier_available=False):
    trial_dir = Path(trial_dir).resolve()
    task_dir = Path(task_dir).resolve() if task_dir else None
    output_dir = Path(output_dir).resolve()
    trajectory = trial_dir / "agent/trajectory.json"
    if not trajectory.is_file():
        raise FileNotFoundError(f"ATIF trajectory not found: {trajectory}")
    trajectory_data = json.loads(trajectory.read_text())
    steps = trajectory_data.get("steps", [])
    step_ids = [int(step["step_id"]) for step in steps]
    source_counts = {}
    for step in steps:
        source = str(step.get("source", "unknown"))
        source_counts[source] = source_counts.get(source, 0) + 1
    trajectory_summary = {
        "path": "agent/trajectory.json",
        "schema_version": trajectory_data.get("schema_version"),
        "format": "ATIF" if str(trajectory_data.get("schema_version", "")).startswith("ATIF-") else "native-record-index",
        "step_count": len(steps),
        "first_step_id": min(step_ids) if step_ids else None,
        "last_step_id": max(step_ids) if step_ids else None,
        "source_counts": source_counts,
        "timestamped_steps": sum(1 for step in steps if step.get("timestamp")),
    }
    inventory = []
    source_ids = set()
    for index, path in enumerate(iter_materials(trial_dir, task_dir), start=1):
        source_id = f"src-{index:05d}"
        source_ids.add(source_id)
        inventory.append({
            "source_id": source_id,
            "path": str(path.resolve()),
            "bytes": path.stat().st_size,
            "sha256": file_hash(path),
            "kind": "trajectory" if path == trajectory else "file",
        })
    task_spec_path = task_dir / "instruction.md" if task_dir else None
    user_step = next((step for step in steps if step.get("source") == "user" and step.get("message")), None)
    agent_message = None if user_step is None else {
        "available": True,
        "source": "agent/trajectory.json",
        "step_id": user_step["step_id"],
        "text": user_step["message"],
        "source_sha256": file_hash(trajectory),
    }
    if task_spec_path and task_spec_path.is_file():
        task_spec = {"source": str(task_spec_path), "text": task_spec_path.read_text(), "fallback_used": False}
    else:
        if user_step is None:
            raise ValueError("Task specification is unavailable in both instruction file and ATIF user messages")
        task_spec = {
            "source": f"agent/trajectory.json#step={user_step['step_id']}",
            "text": user_step["message"],
            "fallback_used": True,
        }
    benchmark_source = next((item for item in inventory if task_spec_path and item["path"] == str(task_spec_path.resolve())), None)
    agent_source = next((item for item in inventory if item["path"] == str(trajectory.resolve())), None)
    benchmark_specification = {
        "available": bool(task_spec_path and task_spec_path.is_file()),
        "source_id": benchmark_source["source_id"] if benchmark_source else None,
        "source": str(task_spec_path) if task_spec_path and task_spec_path.is_file() else None,
        "sha256": benchmark_source["sha256"] if benchmark_source else None,
        "text": task_spec["text"] if task_spec_path and task_spec_path.is_file() else None,
    }
    if agent_message is not None:
        agent_message["source_id"] = agent_source["source_id"] if agent_source else None
    task_sources = {
        "benchmark_specification": benchmark_specification,
        "agent_message": agent_message or {"available": False, "source": None, "source_id": None, "step_id": None, "text": None, "source_sha256": None},
        "relationship_status": (
            "missing_both" if not benchmark_specification["available"] and agent_message is None else
            "only_agent_message" if not benchmark_specification["available"] else
            "only_benchmark_specification" if agent_message is None else
            "exact_match" if benchmark_specification["text"] == agent_message["text"] else "text_differs"
        ),
    }
    runtime_markers = {"process-events.jsonl", "file-events.jsonl", "runtime-events.jsonl", "collector-events.jsonl", "graph.json"}
    runtime_files = [item for item in inventory if Path(item["path"]).name.lower() in runtime_markers]
    trajectory_is_atif = trajectory_summary["format"] == "ATIF"
    capabilities = {
        "atif": trajectory_is_atif,
        "native_trace_index": not trajectory_is_atif,
        "runtime_trace": bool(runtime_files),
        "verification": bool(verifier_available),
        "tools": ["audit_evidence", "audit_memory", "audit_reference"] + (["audit_verify"] if verifier_available else []) + (["audit_trace"] if runtime_files else []),
    }
    manifest = {
        "trial_id": trial_id,
        "trial_dir": str(trial_dir),
        "task_dir": str(task_dir) if task_dir else None,
        "task_spec": task_spec,
        "task_sources": task_sources,
        "trajectory": trajectory_summary,
        "inventory": inventory,
        "capabilities": capabilities,
    }
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "inventory.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (output_dir / "user-task.md").write_text(task_prompt(trial_id, task_spec, task_sources, inventory, capabilities, trajectory_summary))
    return manifest
