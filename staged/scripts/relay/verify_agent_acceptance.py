"""Validate a redacted manifest of agent-network acceptance evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_REQUIRED_CHECKS = {
    "unauthorized_peer": ("rejected", "receiver_authorization"),
    "revoked_peer": ("rejected", "receiver_authorization"),
    "wrong_workspace": ("rejected", "receiver_authorization"),
    "transport_replay": ("rejected", "transport_replay"),
    "application_duplicate": ("suppressed", "application_deduplication"),
    "cancellation": ("cancelled", "application"),
    "reconnect_restart": ("recovered", "application"),
    "tls_binding": ("verified", "tls_identity_session"),
}
_REQUIRED_EVIDENCE = {
    "unauthorized_peer": {
        "receiver_rejection": {"receiver", "reason"},
        "receiver_no_effect": {"receiver"},
    },
    "revoked_peer": {
        "receiver_rejection": {"receiver", "reason"},
        "receiver_no_effect": {"receiver"},
    },
    "wrong_workspace": {
        "receiver_rejection": {"receiver", "reason"},
        "receiver_no_effect": {"receiver"},
    },
    "transport_replay": {
        "transport_replay_rejected": {"record_id"},
    },
    "application_duplicate": {
        "application_duplicate_suppressed": {"task_id"},
    },
    "cancellation": {
        "cancellation_acknowledged": {"task_id"},
        "tool_effect_absent": {"task_id"},
    },
    "reconnect_restart": {
        "task_recovered": {"task_id", "sender_result"},
    },
    "tls_binding": {
        "changed_binding_rejected": {"peer"},
        "valid_binding_verified": {"peer"},
    },
}
_EXPECTED_EVIDENCE_VALUES = {
    "unauthorized_peer": {
        "receiver_rejection": {"reason": "unauthorized_peer"},
        "receiver_no_effect": {"task_effect": False, "tool_effect": False},
    },
    "revoked_peer": {
        "receiver_rejection": {"reason": "revoked_peer"},
        "receiver_no_effect": {"task_effect": False, "tool_effect": False},
    },
    "wrong_workspace": {
        "receiver_rejection": {"reason": "workspace_mismatch"},
        "receiver_no_effect": {"task_effect": False, "tool_effect": False},
    },
}


def _is_object(value: Any) -> bool:
    return isinstance(value, dict)


def _check_evidence(check: Any, name: str, errors: list[str]) -> list[dict]:
    if not _is_object(check):
        errors.append(f"{name}: check must be an object")
        return []
    evidence = check.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        errors.append(f"{name}: evidence is missing")
        return []
    if any(
        not _is_object(record)
        or not isinstance(record.get("id"), str)
        or not record["id"]
        for record in evidence
    ):
        errors.append(f"{name}: every evidence record needs an id")
        return []
    return evidence


def _verify_run(run: Any, mode: str, errors: list[str]) -> list[dict]:
    prefix = f"{mode}"
    if not _is_object(run):
        errors.append(f"{prefix}: run must be an object")
        return []
    if run.get("mode") != mode:
        errors.append(f"{prefix}: run mode does not match its slot")
    if not isinstance(run.get("version"), str) or not run["version"].strip():
        errors.append(f"{prefix}: artifact version is required")
    if mode == "source" and not _COMMIT.fullmatch(str(run.get("commit", ""))):
        errors.append("source: a full lowercase commit SHA is required")
    if mode == "installed" and run.get("verified") is not True:
        errors.append("installed: installed artifact verification is required")

    topology = run.get("topology")
    if (
        not _is_object(topology)
        or topology.get("kind") not in {"controlled-hosts", "isolated-devices"}
        or not isinstance(topology.get("endpoints"), list)
        or len(topology["endpoints"]) < 2
        or not all(isinstance(item, str) and item for item in topology["endpoints"])
        or len(set(topology["endpoints"])) != len(topology["endpoints"])
    ):
        errors.append(f"{prefix}: at least two named controlled endpoints are required")

    checks = run.get("checks")
    if not _is_object(checks):
        errors.append(f"{prefix}: checks must be an object")
        return []
    all_evidence: list[dict] = []
    task_check = checks.get("task_reply")
    task_name = f"{prefix}.task_reply"
    task_evidence = _check_evidence(task_check, task_name, errors)
    if not _is_object(task_check) or task_check.get("outcome") != "passed":
        errors.append(f"{task_name}: outcome must be passed")
    if not _is_object(task_check) or task_check.get("boundary") != "application":
        errors.append(f"{task_name}: proof must reach the application boundary")
    all_evidence.extend(task_evidence)
    if len(task_evidence) < 4:
        errors.append(
            f"{task_name}: sender-task, authorization-grant, receiver-tool, and "
            "sender-result evidence are required"
        )
    else:
        task_ids = [record.get("task_id") for record in task_evidence]
        if (
            not all(isinstance(task_id, str) and task_id for task_id in task_ids)
            or len(set(task_ids)) != 1
        ):
            errors.append(f"{task_name}: evidence must share one task_id")
        role_fields = {
            "sender_task": ("sender", "receiver"),
            "authorization_grant": ("sender",),
            "receiver_tool": ("receiver", "tool"),
            "sender_result": ("sender", "result"),
        }
        role_records: dict[str, list[dict]] = {}
        for event, fields in role_fields.items():
            event_records = [record for record in task_evidence if record.get("event") == event]
            role_records[event] = event_records
            if not event_records or not any(
                all(isinstance(record.get(field), str) and record[field] for field in fields)
                for record in event_records
            ):
                errors.append(f"{task_name}: {event} evidence with required fields is required")
        sender_task = role_records["sender_task"]
        authorization_grant = role_records["authorization_grant"]
        receiver_tool = role_records["receiver_tool"]
        sender_result = role_records["sender_result"]
        task_senders = {
            record["sender"] for record in sender_task if isinstance(record.get("sender"), str)
        }
        result_senders = {
            record["sender"] for record in sender_result if isinstance(record.get("sender"), str)
        }
        grant_senders = {
            record["sender"]
            for record in authorization_grant
            if isinstance(record.get("sender"), str)
        }
        task_receivers = {
            record["receiver"]
            for record in sender_task
            if isinstance(record.get("receiver"), str)
        }
        tool_receivers = {
            record["receiver"]
            for record in receiver_tool
            if isinstance(record.get("receiver"), str)
        }
        if (
            len(task_senders) != 1
            or task_senders != result_senders
            or task_senders != grant_senders
            or len(task_receivers) != 1
            or task_receivers != tool_receivers
        ):
            errors.append(f"{task_name}: sender, grant, and receiver identities must correlate")

    for name, (outcome, boundary) in _REQUIRED_CHECKS.items():
        check_name = f"{prefix}.{name}"
        check = checks.get(name)
        records = _check_evidence(check, check_name, errors)
        all_evidence.extend(records)
        if not _is_object(check):
            continue
        if check.get("outcome") != outcome:
            errors.append(f"{check_name}: outcome must be {outcome}")
        if check.get("boundary") != boundary:
            errors.append(f"{check_name}: evidence must reach {boundary}")
        event_fields = _REQUIRED_EVIDENCE[name]
        expected_values = _EXPECTED_EVIDENCE_VALUES.get(name, {})
        event_records: dict[str, dict] = {}
        for event, fields in event_fields.items():
            matching = [record for record in records if record.get("event") == event]
            valid = next(
                (
                    record
                    for record in matching
                    if all(
                        isinstance(record.get(field), str) and record[field]
                        for field in fields
                    )
                    and all(
                        record.get(field) == value
                        and (not isinstance(value, bool) or record.get(field) is value)
                        for field, value in expected_values.get(event, {}).items()
                    )
                ),
                None,
            )
            if valid is None:
                errors.append(f"{check_name}: {event} evidence with required fields is required")
            else:
                event_records[event] = valid
        shared_fields = set.intersection(
            *(set(fields) for fields in event_fields.values())
        ) if len(event_fields) > 1 else set()
        for field in shared_fields:
            values = [record[field] for record in event_records.values()]
            if len(values) == len(event_fields) and len(set(values)) != 1:
                errors.append(f"{check_name}: {field} must correlate across evidence events")
        if name == "cancellation" and check.get("late_tool_effect") is not False:
            errors.append(f"{check_name}: late_tool_effect must be false")
    return all_evidence


def verify_manifest(manifest: Any) -> list[str]:
    """Return safe, field-oriented validation errors; an empty list means valid."""
    errors: list[str] = []
    if not _is_object(manifest):
        return ["manifest: expected an object"]
    schema_version = manifest.get("schema_version")
    if (
        not isinstance(schema_version, int)
        or isinstance(schema_version, bool)
        or schema_version != 1
    ):
        errors.append("manifest: schema_version must be 1")
    if not isinstance(manifest.get("run_id"), str) or not manifest["run_id"].strip():
        errors.append("manifest: run_id is required")

    runs = manifest.get("runs")
    if (
        not isinstance(runs, list)
        or len(runs) != 2
        or any(not _is_object(run) for run in runs)
    ):
        return errors + ["manifest: exactly one source and one installed run are required"]
    modes = [run.get("mode") for run in runs]
    if not all(isinstance(mode, str) for mode in modes) or set(modes) != {
        "source",
        "installed",
    }:
        return errors + ["manifest: exactly one source and one installed run are required"]

    all_evidence: list[dict] = []
    for mode in ("source", "installed"):
        run = next(item for item in runs if item.get("mode") == mode)
        all_evidence.extend(_verify_run(run, mode, errors))

    seen: set[str] = set()
    for record in all_evidence:
        evidence_id = record.get("id")
        if evidence_id in seen:
            errors.append("manifest: evidence ids must be unique across runs")
        seen.add(evidence_id)
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="redacted acceptance manifest JSON")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        print("manifest: could not read valid JSON", file=sys.stderr)
        return 2
    errors = verify_manifest(manifest)
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1
    print("PASS agent-network acceptance evidence is complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
