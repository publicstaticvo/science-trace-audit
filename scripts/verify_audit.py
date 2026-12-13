"""Run a property check inside Harbor's restricted read-only verifier."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from harbor.science.judge.restricted import RestrictedCodeConfig, RestrictedExecutor


def main():
    request = json.load(sys.stdin)
    if not request.get("finding_id"):
        raise ValueError("Restricted verification must be linked to a Finding ID")
    manifest = json.loads(Path(request["manifest_path"]).read_text())
    source_map = {item["source_id"]: item for item in manifest["inventory"]}
    inputs = {}
    metadata = []
    for source_id in request["source_ids"]:
        source = source_map.get(source_id)
        if source is None:
            raise KeyError(f"Unknown evidence source ID: {source_id}")
        inputs[source_id] = Path(source["path"])
        metadata.append({"alias": source_id, "sha256": source["sha256"]})
    executor = RestrictedExecutor(
        RestrictedCodeConfig(
            image=request["image"],
            max_timeout_seconds=30,
            cpu_seconds=10,
            memory_mb=512,
            pids_limit=32,
            output_limit_bytes=8192,
            scratch_mb=32,
        ),
        Path(request["audit_dir"]),
    )
    result = executor.execute(
        code=request["code"],
        inputs=inputs,
        input_metadata=metadata,
        timeout_seconds=request.get("timeout_seconds", 20),
    )
    result["target_property"] = request["target_property"]
    result["finding_id"] = request["finding_id"]
    result["source_ids"] = request["source_ids"]
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
