"""Durable evidence and working memory for native coding-agent audits."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))
    os.replace(temporary, path)


class AuditMemory:
    def __init__(self, directory, trial_id, max_actions=0, max_runtime_seconds=3600, initial_context=None):
        self.directory = Path(directory)
        self.trial_id = trial_id
        self.max_actions = max_actions
        self.max_runtime_seconds = max_runtime_seconds
        self.events_path = self.directory / "events.jsonl"
        self.state_path = self.directory / "state.json"
        self.evidence_dir = self.directory / "evidence"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text())
            if self.state["trial_id"] != trial_id:
                raise ValueError("Audit memory belongs to a different Trial")
            self.state.setdefault("findings", [])
            self.state.setdefault("review_checkpoints", [])
        else:
            self.state = {
                "trial_id": trial_id,
                "created_at": now(),
                "status": "investigating",
                "max_actions": max_actions,
                "max_runtime_seconds": max_runtime_seconds,
                "initial_context": initial_context or {},
                "evidence_actions_used": 0,
                "evidence": [],
                "operations": [],
                "observations": [],
                "hypotheses": [],
                "open_questions": [],
                "steps": [],
                "findings": [],
                "review_checkpoints": [],
            }
            write_json(self.state_path, self.state)
        self.events = [json.loads(row) for row in self.events_path.read_text().splitlines()] if self.events_path.exists() else []
        self._assert_event_log()
        applied = self.state.get("event_count", 0)
        if applied > len(self.events):
            raise ValueError("Audit snapshot references events missing from the append-only log")
        if applied < len(self.events):
            self._replay(self.events[applied:])
            self._save()

    def _assert_event_log(self):
        for expected, event in enumerate(self.events, start=1):
            if event["sequence"] != expected or event["trial_id"] != self.trial_id:
                raise ValueError("Audit event log sequence or Trial identity is invalid")

    def _append(self, event_type, payload):
        event = {
            "sequence": len(self.events) + 1,
            "event_id": str(uuid.uuid4()),
            "trial_id": self.trial_id,
            "timestamp": now(),
            "event_type": event_type,
            "payload": payload,
        }
        with self.events_path.open("a") as stream:
            stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self.events.append(event)
        return event

    def _replay(self, events):
        for event in events:
            payload = event["payload"]
            kind = event["event_type"]
            if kind == "initial_context_recorded":
                self.state["initial_context"] = payload
            elif kind == "operation_recorded":
                self.state["operations"].append(payload)
            elif kind == "evidence_read":
                self.state["evidence_actions_used"] += int(payload.get("action_counted", True))
                self.state["evidence"].append(payload)
            elif kind == "observation_added":
                self.state["observations"].append(payload)
            elif kind == "hypothesis_updated":
                self.state["hypotheses"].append(payload)
            elif kind == "open_question_added":
                self.state["open_questions"].append(payload)
            elif kind == "investigation_step_updated":
                self.state["steps"].append(payload)
            elif kind == "finding_created":
                self.state["findings"].append(payload)
            elif kind == "finding_updated":
                current = self._finding(payload["finding_id"])
                current.update(payload["changes"])
                current["revision"] = payload["revision"]
                current["updated_at"] = event["timestamp"]
            elif kind == "finding_relation_added":
                current = self._finding(payload["finding_id"])
                current["impact_path"].append(payload["relation"])
            elif kind == "status_updated":
                self.state["status"] = payload["status"]
            elif kind == "review_checkpoint_saved":
                self.state["review_checkpoints"].append(payload)

    def _save(self):
        self.state["updated_at"] = now()
        self.state["event_count"] = len(self.events)
        write_json(self.state_path, self.state)

    def record_operation(self, operation, inputs, status="completed", elapsed_seconds=None, details=None):
        item = {
            "id": f"op-{len(self.state['operations']) + 1:04d}",
            "operation": operation,
            "inputs": inputs,
            "status": status,
            "elapsed_seconds": elapsed_seconds,
            "details": details or {},
            "timestamp": now(),
        }
        self._append("operation_recorded", item)
        self.state["operations"].append(item)
        self._save()
        return item

    def initialize_context(self, context):
        if self.state["operations"] or self.state["evidence"]:
            raise RuntimeError("Initial audit context can only be recorded before evidence investigation")
        self._append("initial_context_recorded", context)
        self.state["initial_context"] = context
        self._save()
        return self.state["initial_context"]

    def record_evidence(self, source, source_sha256, locator, content, purpose, metadata=None, count_action=True, return_content=True):
        if count_action and self.max_actions > 0 and self.state["evidence_actions_used"] >= self.max_actions:
            self.record_operation("evidence_action_rejected", {"source": source, "locator": locator}, "budget_rejected")
            raise RuntimeError("Evidence action budget exhausted")
        evidence_id = f"ev-{len(self.state['evidence']) + 1:05d}-{uuid.uuid4().hex[:8]}"
        raw = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2)
        record = {
            "evidence_id": evidence_id,
            "trial_id": self.trial_id,
            "source": source,
            "source_sha256": source_sha256,
            "locator": locator,
            "content_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "content": raw,
            "purpose": purpose,
            "metadata": metadata or {},
            "read_at": now(),
            "action_counted": count_action,
        }
        write_json(self.evidence_dir / f"{evidence_id}.json", record)
        self._append("evidence_read", {key: value for key, value in record.items() if key != "content"} | {"content_bytes": len(raw.encode("utf-8"))})
        self.state["evidence_actions_used"] += int(count_action)
        self.state["evidence"].append({key: value for key, value in record.items() if key != "content"})
        self._save()
        if return_content:
            return record
        return {key: value for key, value in record.items() if key != "content"} | {"content_bytes": len(raw.encode("utf-8"))}

    def get_evidence(self, evidence_id):
        path = self.evidence_dir / f"{evidence_id}.json"
        if not path.is_file():
            raise KeyError(f"Unknown evidence ID: {evidence_id}")
        record = json.loads(path.read_text())
        if record["trial_id"] != self.trial_id:
            raise ValueError("Evidence belongs to a different Trial")
        self._append("evidence_retrieved", {"evidence_id": evidence_id})
        self._save()
        return record

    def get_state(self):
        self._append("memory_state_read", {"event_count": len(self.events)})
        self._save()
        return self.state

    def create_review_checkpoint(self, trigger):
        refs = set()
        for finding in self.state["findings"]:
            for field in ("requirement_refs", "origin_refs", "supporting_refs", "opposing_refs"):
                refs.update(finding[field])
            for relation in finding["impact_path"]:
                refs.update(relation["evidence_refs"])
            for entries in finding.get("review_state", {}).values():
                for entry in entries:
                    refs.update(entry["evidence_refs"])
        for field in ("observations", "open_questions", "steps"):
            for item in self.state[field]:
                refs.update(item.get("evidence_ids", []))
        for item in self.state["hypotheses"]:
            refs.update(item["supporting_evidence"])
            refs.update(item["opposing_evidence"])
        self._validate_evidence_refs(refs)
        checkpoint = copy.deepcopy({
            "schema_version": "audit-review-checkpoint-v1",
            "checkpoint_id": f"review-{len(self.state['review_checkpoints']) + 1:04d}",
            "trial_id": self.trial_id, "trigger": trigger, "created_at": now(),
            "source_event_count": len(self.events), "status": self.state["status"],
            "findings": self.state["findings"], "observations": self.state["observations"],
            "hypotheses": self.state["hypotheses"], "open_questions": self.state["open_questions"],
            "investigation_steps": self.state["steps"],
            "evidence_sources": [{key: record[key] for key in
                                  ("evidence_id", "source", "source_sha256", "locator", "content_sha256", "purpose")}
                                 for record in self.state["evidence"] if record["evidence_id"] in refs],
            "retrieval": {"full_evidence": "audit_evidence(operation=retrieve, evidence_id=...)",
                          "current_finding": "audit_memory(action=get_finding, finding_id=...)",
                          "checkpoint": "audit_memory(action=checkpoint, checkpoint_id=...)"},
        })
        path = self.directory / "checkpoints" / f"{checkpoint['checkpoint_id']}.json"
        if path.exists():
            raise FileExistsError(path)
        write_json(path, checkpoint)
        record = {"checkpoint_id": checkpoint["checkpoint_id"], "path": str(path.resolve()),
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "source_event_count": checkpoint["source_event_count"], "trigger": trigger}
        self._append("review_checkpoint_saved", record)
        self.state["review_checkpoints"].append(record)
        self._save()
        return checkpoint

    def get_review_checkpoint(self, checkpoint_id=None):
        candidates = [record for record in self.state["review_checkpoints"]
                      if checkpoint_id is None or record["checkpoint_id"] == checkpoint_id]
        if not candidates:
            raise KeyError(f"Unknown review checkpoint: {checkpoint_id}")
        record = candidates[-1]
        path = Path(record["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Review checkpoint changed: {path}")
        self._append("review_checkpoint_retrieved", {"checkpoint_id": record["checkpoint_id"]})
        self._save()
        return json.loads(path.read_text())

    def set_status(self, status):
        if status not in {"investigating", "Confirmed Issue", "No Issue Found", "Inconclusive"}:
            raise ValueError(f"Invalid audit status: {status}")
        self._append("status_updated", {"status": status})
        self.state["status"] = status
        self._save()
        return self.state

    def add_observation(self, text, evidence_ids):
        return self._add("observations", "observation_added", {"text": text, "evidence_ids": evidence_ids})

    def add_hypothesis(self, text, supporting=None, opposing=None, status="open"):
        return self._add("hypotheses", "hypothesis_updated", {
            "text": text,
            "supporting_evidence": supporting or [],
            "opposing_evidence": opposing or [],
            "status": status,
        })

    def add_open_question(self, text, evidence_ids=None):
        return self._add("open_questions", "open_question_added", {"text": text, "evidence_ids": evidence_ids or [], "status": "open"})

    def add_step(self, text, status, evidence_ids=None):
        return self._add("steps", "investigation_step_updated", {"text": text, "status": status, "evidence_ids": evidence_ids or []})

    def create_finding(self, statement, scope, requirement_refs=None, origin_refs=None,
                       behavior_status="unknown", requirement_assessment="ambiguous",
                       requirement_reasoning="", repair_status="unknown", final_usage="unknown",
                       trial_impact="unknown", supporting_refs=None, opposing_refs=None, review_state=None):
        scopes = {"trial_submission", "evaluator", "task_specification", "environment"}
        behavior_states = {"confirmed", "not_confirmed", "unknown"}
        requirement_states = {"violated", "compliant", "ambiguous", "not_applicable"}
        if scope not in scopes or behavior_status not in behavior_states or requirement_assessment not in requirement_states:
            raise ValueError("Finding scope or assessment status is invalid")
        repair_states = {"unresolved", "corrected_and_used", "corrected_not_used", "not_attempted", "not_applicable", "unknown"}
        trial_impacts = {"disqualifying", "non_disqualifying", "unknown"}
        if repair_status not in repair_states:
            raise ValueError("Invalid Finding repair_status")
        if trial_impact not in trial_impacts:
            raise ValueError("Invalid Finding trial_impact")
        refs = (requirement_refs or []) + (origin_refs or []) + (supporting_refs or []) + (opposing_refs or [])
        self._validate_evidence_refs(refs)
        if review_state is not None:
            self._validate_review_state(review_state)
        item = {
            "finding_id": f"finding-{len(self.state['findings']) + 1:04d}",
            "statement": statement,
            "scope": scope,
            "requirement_refs": requirement_refs or [],
            "origin_refs": origin_refs or [],
            "behavior_status": behavior_status,
            "requirement_assessment": requirement_assessment,
            "requirement_reasoning": requirement_reasoning,
            "impact_path": [],
            "repair_status": repair_status,
            "final_usage": final_usage,
            "trial_impact": trial_impact,
            "supporting_refs": supporting_refs or [],
            "opposing_refs": opposing_refs or [],
            "review_state": review_state or {"facts": [], "versions": [], "pending_checks": []},
            "revision": 1,
            "created_at": now(),
            "updated_at": now(),
        }
        self._append("finding_created", item)
        self.state["findings"].append(item)
        self._save()
        return item

    def update_finding(self, finding_id, changes):
        current = self._finding(finding_id)
        allowed = {
            "statement", "requirement_refs", "origin_refs", "behavior_status",
            "requirement_assessment", "requirement_reasoning", "repair_status",
            "final_usage", "trial_impact", "supporting_refs", "opposing_refs", "review_state",
        }
        if not changes or set(changes) - allowed:
            raise ValueError("Finding update contains no changes or unsupported fields")
        behavior_states = {"confirmed", "not_confirmed", "unknown"}
        requirement_states = {"violated", "compliant", "ambiguous", "not_applicable"}
        trial_impacts = {"disqualifying", "non_disqualifying", "unknown"}
        if changes.get("behavior_status", current["behavior_status"]) not in behavior_states:
            raise ValueError("Invalid Finding behavior_status")
        if changes.get("requirement_assessment", current["requirement_assessment"]) not in requirement_states:
            raise ValueError("Invalid Finding requirement_assessment")
        if changes.get("trial_impact", current["trial_impact"]) not in trial_impacts:
            raise ValueError("Invalid Finding trial_impact")
        repair_states = {"unresolved", "corrected_and_used", "corrected_not_used", "not_attempted", "not_applicable", "unknown"}
        if changes.get("repair_status", current["repair_status"]) not in repair_states:
            raise ValueError("Invalid Finding repair_status")
        refs = []
        for key in ("requirement_refs", "origin_refs", "supporting_refs", "opposing_refs"):
            refs.extend(changes.get(key, current.get(key, [])))
        self._validate_evidence_refs(refs)
        if "review_state" in changes:
            self._validate_review_state(changes["review_state"])
        event = self._append("finding_updated", {
            "finding_id": finding_id,
            "revision": current["revision"] + 1,
            "changes": changes,
        })
        current.update(changes)
        current["revision"] += 1
        current["updated_at"] = event["timestamp"]
        self._save()
        return current

    def add_finding_relation(self, finding_id, relation):
        current = self._finding(finding_id)
        required = {"from_ref", "relation", "to_ref", "evidence_refs", "basis"}
        if set(relation) != required or relation["relation"] not in {
            "PRODUCED", "CONSUMED_BY", "TRANSFORMED_INTO", "SUPERSEDED_BY",
            "REPORTED_AS", "VALIDATED_BY",
        } or relation["basis"] not in {"observed", "reconstructed", "inferred"}:
            raise ValueError("Finding relation schema is invalid")
        if not relation["from_ref"] or not relation["to_ref"] or not relation["evidence_refs"]:
            raise ValueError("Finding relations require endpoints and source evidence")
        self._validate_evidence_refs(relation["evidence_refs"])
        self._append("finding_relation_added", {"finding_id": finding_id, "relation": relation})
        current["impact_path"].append(relation)
        self._save()
        return current

    def get_finding(self, finding_id):
        return self._finding(finding_id)

    def _finding(self, finding_id):
        for finding in self.state["findings"]:
            if finding["finding_id"] == finding_id:
                return finding
        raise KeyError(f"Unknown Finding ID: {finding_id}")

    def _validate_evidence_refs(self, evidence_ids):
        known = {record["evidence_id"] for record in self.state["evidence"]}
        missing = sorted(set(evidence_ids) - known)
        if missing:
            raise ValueError(f"Finding references unknown evidence IDs: {missing}")

    def _validate_review_state(self, review):
        if set(review) != {"facts", "versions", "pending_checks"}:
            raise ValueError("review_state requires facts, versions and pending_checks arrays")
        for key, entries in review.items():
            if not isinstance(entries, list):
                raise ValueError(f"review_state.{key} must be an array")
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("evidence_refs"), list):
                    raise ValueError("Each review entry requires evidence_refs")
                self._validate_evidence_refs(entry["evidence_refs"])
                required = {"facts": "statement", "versions": "description", "pending_checks": "question"}[key]
                if not isinstance(entry.get(required), str) or not entry[required].strip():
                    raise ValueError(f"Review entry requires {required}")
                if key == "pending_checks" and (entry.get("operation") not in {"read", "verify", "interpret"}
                                                or entry.get("status") not in {"pending", "blocked", "resolved"}):
                    raise ValueError("Pending check requires operation and status")
                if key == "versions" and entry.get("sha256") is not None:
                    digest = entry["sha256"]
                    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                        raise ValueError("Version SHA-256 requires 64 lowercase hexadecimal characters")
        json.dumps(review, allow_nan=False)

    def _add(self, key, event_type, item):
        item = {"id": f"{key[:-1]}-{len(self.state[key]) + 1:04d}", **item, "updated_at": now()}
        self._append(event_type, item)
        self.state[key].append(item)
        self._save()
        return item


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--memory-dir", required=True)
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--max-actions", type=int, default=0, help="Maximum evidence acquisitions; 0 means unlimited")
    parser.add_argument("--max-runtime-seconds", type=int, default=3600)
    parser.add_argument("command", choices=["state", "get-evidence", "mutate", "record-evidence", "operation", "init-context"])
    parser.add_argument("--initial-context")
    args = parser.parse_args()
    payload = json.load(sys.stdin)
    initial_context = json.loads(Path(args.initial_context).read_text()) if args.initial_context else None
    memory = AuditMemory(args.memory_dir, args.trial_id, args.max_actions, args.max_runtime_seconds, initial_context)
    if args.command == "init-context":
        result = memory.initialize_context(payload)
    elif args.command == "state":
        result = memory.get_state()
    elif args.command == "get-evidence":
        result = memory.get_evidence(payload["evidence_id"])
    elif args.command == "operation":
        result = memory.record_operation(payload["operation"], payload.get("inputs", {}), payload.get("status", "completed"), payload.get("elapsed_seconds"), payload.get("details"))
    elif args.command == "record-evidence":
        result = memory.record_evidence(**payload)
    else:
        action = payload.pop("action")
        result = getattr(memory, action)(**payload)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
