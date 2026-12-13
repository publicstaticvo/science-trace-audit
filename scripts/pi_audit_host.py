"""Launch the same native Pi Judge Host for interactive and batch Trial audits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = Path(__file__).resolve().parents[1]
EXTENSION = SKILL_DIR / "scripts/pi_audit_extension.ts"
PYTHON = ROOT / "harbor/.venv/bin/python"


def sha256(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def load_model_settings(path):
    config = yaml.safe_load(Path(path).read_text())["test_llm"]
    required = ("model", "base_url", "api_key")
    missing = [field for field in required if not config.get(field)]
    if missing:
        raise ValueError(f"Model configuration is missing required fields: {missing}")
    base_url = config["base_url"].rstrip("/")
    if not base_url.endswith("/v1"):
        base_url += "/v1"
    return {
        "model": config["model"],
        "base_url": base_url,
        "api_key": config["api_key"],
        "provider": "science-trace-audit",
        "api": "openai-completions",
        "max_tokens": 7000,
        "thinking": "off",
        "sampling_params": {},
    }


def write_pi_model_config(agent_dir, settings):
    models_path = Path(agent_dir) / "models.json"
    models_path.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "$schema": "https://pi.dev/schemas/models.schema.json",
        "providers": {
            settings["provider"]: {
                "baseUrl": settings["base_url"],
                "api": settings["api"],
                "apiKey": "${SCIENCE_TRACE_AUDIT_API_KEY}",
                "models": [{
                    "id": settings["model"],
                    "name": settings["model"],
                    "contextWindow": 128000,
                    "maxTokens": settings["max_tokens"],
                    "reasoning": False,
                    "input": ["text"],
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }
        },
    }
    models_path.write_text(json.dumps(config, indent=2))
    return models_path


def model_record(settings):
    public = {key: value for key, value in settings.items() if key != "api_key"}
    return {**public, "configuration_sha256": sha256(json.dumps(public, sort_keys=True))}


def skill_record():
    files = [SKILL_DIR / "SKILL.md", *sorted((SKILL_DIR / "references").glob("*.md")), *sorted((SKILL_DIR / "scripts").glob("*.py")), *sorted((SKILL_DIR / "scripts").glob("*.ts"))]
    digests = {str(path.relative_to(SKILL_DIR)): sha256(path.read_text()) for path in files}
    return {"version_sha256": sha256(json.dumps(digests, sort_keys=True)), "files": digests}


def common_command(prepared_dir, settings, interactive):
    prepared_dir = Path(prepared_dir).resolve()
    manifest_path = prepared_dir / "inventory.json"
    manifest = json.loads(manifest_path.read_text())
    capabilities = manifest["capabilities"]
    tool_names = capabilities["tools"]
    command = [
        shutil.which("pi") or "/home/lenovo/.local/bin/pi",
        "--provider", settings["provider"],
        "--model", settings["model"],
        "--thinking", settings["thinking"],
        "--tools", ",".join(tool_names),
        "--no-builtin-tools",
        "--no-mcp",
        "--no-extensions",
        "--no-context-files",
        "--extension", str(EXTENSION),
        "--skill", str(SKILL_DIR / "SKILL.md"),
        "--session-dir", str(prepared_dir / "sessions"),
        "--name", f"science-audit-{manifest['trial_id']}",
    ]
    if not interactive:
        command += ["--print", "--mode", "json"]
    command.append("/skill:science-trace-audit " + (prepared_dir / "user-task.md").read_text())
    return command


def prepare(args):
    from trial_adapter import prepare_trial
    from audit_memory import AuditMemory

    prepared_dir = Path(args.output).resolve()
    image = args.verify_image
    verifier_available = bool(shutil.which("docker") and image and subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0)
    manifest = prepare_trial(args.trial, args.task, prepared_dir, args.trial_id, verifier_available)
    memory_dir = prepared_dir / "memory"
    memory = AuditMemory(memory_dir, args.trial_id, args.max_actions, args.max_runtime_seconds)
    initial_context = {
        "trial_id": args.trial_id,
        "task_spec": manifest["task_spec"],
        "task_sources": manifest["task_sources"],
        "trajectory": manifest["trajectory"],
        "inventory": manifest["inventory"],
        "capabilities": manifest["capabilities"],
    }
    memory.initialize_context(initial_context)
    model = load_model_settings(args.model_config)
    agent_dir = prepared_dir / "pi-agent-config"
    write_pi_model_config(agent_dir, model)
    pi_version = subprocess.run([shutil.which("pi") or "/home/lenovo/.local/bin/pi", "--version"], check=True, capture_output=True, text=True).stdout.strip()
    settings_record = model_record(model)
    run_record = {
        "trial_id": args.trial_id,
        "agent_host": {"name": "Pi", "version": pi_version},
        "model": settings_record,
        "skill": {"path": str(SKILL_DIR / "SKILL.md"), **skill_record()},
        "tools": manifest["capabilities"]["tools"],
        "limits": {"max_actions": args.max_actions, "max_runtime_seconds": args.max_runtime_seconds, "verification_timeout_seconds": 20},
        "mode_commands": {
            "interactive": common_command(prepared_dir, model, True),
            "batch": common_command(prepared_dir, model, False),
        },
    }
    (prepared_dir / "run-config.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=2))
    print(json.dumps({"prepared_dir": str(prepared_dir), "trial_id": args.trial_id, "model": settings_record, "capabilities": manifest["capabilities"], "inventory_count": len(manifest["inventory"])}, ensure_ascii=False, indent=2))


def process_metrics(pid):
    parent_by_pid = {}
    usage_by_pid = {}
    page_size = os.sysconf("SC_PAGE_SIZE")
    ticks = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        stat = entry / "stat"
        if not stat.is_file():
            continue
        try:
            raw_stat = stat.read_text()
        except FileNotFoundError:
            continue
        fields = raw_stat.rsplit(")", 1)[1].split()
        current = int(entry.name)
        parent_by_pid[current] = int(fields[1])
        usage_by_pid[current] = ((int(fields[11]) + int(fields[12])) / ticks, int(fields[21]) * page_size)
    descendants = {pid}
    while True:
        extended = descendants | {child for child, parent in parent_by_pid.items() if parent in descendants}
        if extended == descendants:
            break
        descendants = extended
    return sum(usage_by_pid[item][1] for item in descendants if item in usage_by_pid), sum(usage_by_pid[item][0] for item in descendants if item in usage_by_pid)


def collect_agent_result(event_path):
    events = [json.loads(line) for line in Path(event_path).read_text().splitlines() if line.strip()]
    assistant_messages = [event["message"] for event in events if event.get("type") == "message_end" and event.get("message", {}).get("role") == "assistant"]
    final_message = assistant_messages[-1] if assistant_messages else None
    final_text = "\n".join(block.get("text", "") for block in (final_message or {}).get("content", []) if block.get("type") == "text")
    tool_calls = []
    for message in assistant_messages:
        for block in message.get("content", []):
            if block.get("type") == "toolCall":
                tool_calls.append({"name": block["name"], "arguments": block.get("arguments", {})})
    usage = {key: 0 for key in ("input", "output", "cacheRead", "cacheWrite", "totalTokens")}
    for message in assistant_messages:
        message_usage = message.get("usage", {})
        for key in usage:
            usage[key] += int(message_usage.get(key, 0) or 0)
    status_match = re.search(r"(?im)^\s*(?:#+\s*)?(?:\*\*)?(?:final\s+)?(?:status|状态|最终状态)(?:\*\*)?\s*(?::|：)?\s*[`*_ ]*(Confirmed Issue|No Issue Found|Inconclusive)\b", final_text)
    status = status_match.group(1) if status_match else None
    return {
        "status": status,
        "final_text": final_text,
        "assistant_messages": len(assistant_messages),
        "tool_call_count": len(tool_calls),
        "tool_calls": tool_calls,
        "tool_results": sum(1 for event in events if event.get("type") == "tool_execution_end"),
        "reference_reads": [call["arguments"].get("name") for call in tool_calls if call["name"] == "audit_reference"],
        "evidence_action_requests": sum(1 for call in tool_calls if call["name"] == "audit_evidence" and call["arguments"].get("operation") not in ("retrieve",)),
        "memory_actions": [call["arguments"].get("action") for call in tool_calls if call["name"] == "audit_memory"],
        "complete_evidence_retrievals": [call["arguments"].get("evidence_id") for call in tool_calls if call["name"] == "audit_evidence" and call["arguments"].get("operation") == "retrieve"],
        "token_usage": usage,
    }


def sync_report_status(memory, result):
    if result["status"] in ("Confirmed Issue", "No Issue Found", "Inconclusive") and memory.state.get("status") != result["status"]:
        memory.set_status(result["status"])


def launch(args):
    from audit_memory import AuditMemory

    prepared_dir = Path(args.prepared).resolve()
    manifest = json.loads((prepared_dir / "inventory.json").read_text())
    run_record = json.loads((prepared_dir / "run-config.json").read_text())
    model = load_model_settings(args.model_config)
    if model_record(model) != run_record["model"]:
        raise ValueError("The model configuration differs from the configuration recorded during Trial preparation")
    if skill_record() != {key: value for key, value in run_record["skill"].items() if key != "path"}:
        raise ValueError("The Skill files changed after Trial preparation")
    agent_dir = prepared_dir / "pi-agent-config"
    write_pi_model_config(agent_dir, model)
    environment = os.environ.copy()
    environment["PI_CODING_AGENT_DIR"] = str(agent_dir)
    environment["SCIENCE_TRACE_AUDIT_API_KEY"] = model["api_key"]
    environment["SCIENCE_TRACE_AUDIT_ROOT"] = str(ROOT)
    environment["SCIENCE_TRACE_AUDIT_MANIFEST"] = str(prepared_dir / "inventory.json")
    environment["SCIENCE_TRACE_AUDIT_MEMORY_DIR"] = str(prepared_dir / "memory")
    environment["SCIENCE_TRACE_AUDIT_TRIAL_ID"] = manifest["trial_id"]
    environment["SCIENCE_TRACE_AUDIT_PYTHON"] = str(PYTHON)
    environment["SCIENCE_TRACE_AUDIT_VERIFY_IMAGE"] = args.verify_image
    environment["SCIENCE_TRACE_AUDIT_MAX_ACTIONS"] = str(run_record["limits"]["max_actions"])
    runtime_limit = run_record["limits"]["max_runtime_seconds"]
    environment["SCIENCE_TRACE_AUDIT_MAX_RUNTIME_SECONDS"] = str(runtime_limit)
    command = common_command(prepared_dir, model, args.interactive)
    mode = "interactive" if args.interactive else "batch"
    run_record["last_run"] = {"mode": mode, "started_at_epoch": time.time(), "command": command}
    (prepared_dir / "run-config.json").write_text(json.dumps(run_record, ensure_ascii=False, indent=2))
    stdout_path = prepared_dir / "agent.stdout.jsonl"
    stderr_path = prepared_dir / "agent.stderr.log"
    if args.interactive:
        stdout_stream = None
        stderr_stream = None
    else:
        stdout_stream = stdout_path.open("w")
        stderr_stream = stderr_path.open("w")
    process = subprocess.Popen(command, cwd=prepared_dir, env=environment, stdin=None, stdout=stdout_stream, stderr=stderr_stream, start_new_session=True, text=True)
    start = time.monotonic()
    max_rss = 0
    max_cpu = 0.0
    timed_out = False
    while process.poll() is None:
        rss, cpu = process_metrics(process.pid)
        max_rss = max(max_rss, rss)
        max_cpu = max(max_cpu, cpu)
        if time.monotonic() - start >= runtime_limit:
            timed_out = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
            break
        time.sleep(0.5)
    return_code = process.wait()
    elapsed = time.monotonic() - start
    if stdout_stream:
        stdout_stream.close()
        stderr_stream.close()
    summary = {
        "trial_id": manifest["trial_id"],
        "mode": mode,
        "return_code": return_code,
        "timed_out": timed_out,
        "elapsed_seconds": elapsed,
        "max_rss_bytes": max_rss,
        "max_cpu_seconds": max_cpu,
        "stdout": str(stdout_path) if not args.interactive else None,
        "stderr": str(stderr_path) if not args.interactive else None,
        "session_directory": str(prepared_dir / "sessions"),
    }
    memory = AuditMemory(prepared_dir / "memory", manifest["trial_id"], run_record["limits"]["max_actions"], runtime_limit)
    if not args.interactive and stdout_path.is_file() and stdout_path.stat().st_size:
        collected = collect_agent_result(stdout_path)
        sync_report_status(memory, collected)
        collected["evidence_actions_executed"] = memory.state["evidence_actions_used"]
        collected["evidence_action_failures"] = max(0, collected["evidence_action_requests"] - collected["evidence_actions_executed"])
        summary["agent_result"] = {key: value for key, value in collected.items() if key != "final_text"}
        if collected["final_text"]:
            (prepared_dir / "final-report.md").write_text(collected["final_text"])
        (prepared_dir / "result.json").write_text(json.dumps(collected, ensure_ascii=False, indent=2))
    (prepared_dir / f"run-{mode}-result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    memory.record_operation("agent_host_run", {"mode": mode, "model": run_record["model"], "agent_host": run_record["agent_host"]}, "timeout" if timed_out else "completed" if return_code == 0 else "failed", elapsed, summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if return_code != 0 and not timed_out:
        raise SystemExit(return_code)


def recollect(args):
    from audit_memory import AuditMemory

    prepared_dir = Path(args.prepared).resolve()
    event_path = prepared_dir / "agent.stdout.jsonl"
    result = collect_agent_result(event_path)
    inventory = json.loads((prepared_dir / "inventory.json").read_text())
    memory = AuditMemory(prepared_dir / "memory", inventory["trial_id"])
    sync_report_status(memory, result)
    result["evidence_actions_executed"] = memory.state["evidence_actions_used"]
    result["evidence_action_failures"] = max(0, result["evidence_action_requests"] - result["evidence_actions_executed"])
    if result["status"] is None and memory.state.get("status") in ("Confirmed Issue", "No Issue Found", "Inconclusive"):
        result["status"] = memory.state["status"]
    (prepared_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    if result["final_text"]:
        (prepared_dir / "final-report.md").write_text(result["final_text"])
    run_path = prepared_dir / "run-batch-result.json"
    if run_path.is_file():
        run_summary = json.loads(run_path.read_text())
        run_summary["agent_result"] = {key: value for key, value in result.items() if key != "final_text"}
        run_path.write_text(json.dumps(run_summary, ensure_ascii=False, indent=2))
    print(json.dumps({key: value for key, value in result.items() if key != "final_text"}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--trial", required=True)
    prepare_parser.add_argument("--task")
    prepare_parser.add_argument("--trial-id", required=True)
    prepare_parser.add_argument("--output", required=True)
    prepare_parser.add_argument("--model-config", default=str(ROOT / "advanced-model.yaml"))
    prepare_parser.add_argument("--verify-image", default="harbor-science-restricted:2")
    prepare_parser.add_argument("--max-actions", type=int, default=0, help="Maximum evidence acquisitions; 0 means unlimited")
    prepare_parser.add_argument("--max-runtime-seconds", type=int, default=3600)
    prepare_parser.set_defaults(function=prepare)
    launch_parser = subparsers.add_parser("run")
    launch_parser.add_argument("--prepared", required=True)
    launch_parser.add_argument("--model-config", default=str(ROOT / "advanced-model.yaml"))
    launch_parser.add_argument("--verify-image", default="harbor-science-restricted:2")
    launch_parser.add_argument("--interactive", action="store_true")
    launch_parser.set_defaults(function=launch)
    collect_parser = subparsers.add_parser("collect")
    collect_parser.add_argument("--prepared", required=True)
    collect_parser.set_defaults(function=recollect)
    args = parser.parse_args()
    args.function(args)


if __name__ == "__main__":
    main()
