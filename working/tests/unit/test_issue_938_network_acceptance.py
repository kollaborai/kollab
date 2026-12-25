import copy

import pytest

from scripts.relay.verify_agent_acceptance import verify_manifest


def valid_manifest():
    checks = {
        "task_reply": {
            "outcome": "passed",
            "boundary": "application",
            "evidence": [
                {
                    "id": "sender-task",
                    "event": "sender_task",
                    "task_id": "task-1",
                    "sender": "sender",
                    "receiver": "receiver",
                },
                {
                    "id": "authorization-grant",
                    "event": "authorization_grant",
                    "task_id": "task-1",
                    "sender": "sender",
                },
                {
                    "id": "receiver-tool",
                    "event": "receiver_tool",
                    "task_id": "task-1",
                    "tool": "file_create",
                    "receiver": "receiver",
                },
                {
                    "id": "sender-result",
                    "event": "sender_result",
                    "task_id": "task-1",
                    "result": "completed",
                    "sender": "sender",
                },
            ],
        },
        "unauthorized_peer": {
            "outcome": "rejected",
            "boundary": "receiver_authorization",
            "evidence": [
                {
                    "id": "unauthorized-1",
                    "event": "receiver_rejection",
                    "receiver": "receiver",
                    "reason": "unauthorized_peer",
                },
                {
                    "id": "unauthorized-no-effect-1",
                    "event": "receiver_no_effect",
                    "receiver": "receiver",
                    "task_effect": False,
                    "tool_effect": False,
                },
            ],
        },
        "revoked_peer": {
            "outcome": "rejected",
            "boundary": "receiver_authorization",
            "evidence": [
                {
                    "id": "revoked-1",
                    "event": "receiver_rejection",
                    "receiver": "receiver",
                    "reason": "revoked_peer",
                },
                {
                    "id": "revoked-no-effect-1",
                    "event": "receiver_no_effect",
                    "receiver": "receiver",
                    "task_effect": False,
                    "tool_effect": False,
                },
            ],
        },
        "wrong_workspace": {
            "outcome": "rejected",
            "boundary": "receiver_authorization",
            "evidence": [
                {
                    "id": "workspace-1",
                    "event": "receiver_rejection",
                    "receiver": "receiver",
                    "reason": "workspace_mismatch",
                },
                {
                    "id": "workspace-no-effect-1",
                    "event": "receiver_no_effect",
                    "receiver": "receiver",
                    "task_effect": False,
                    "tool_effect": False,
                },
            ],
        },
        "transport_replay": {
            "outcome": "rejected",
            "boundary": "transport_replay",
            "evidence": [
                {
                    "id": "replay-1",
                    "event": "transport_replay_rejected",
                    "record_id": "record-1",
                }
            ],
        },
        "application_duplicate": {
            "outcome": "suppressed",
            "boundary": "application_deduplication",
            "evidence": [
                {
                    "id": "duplicate-1",
                    "event": "application_duplicate_suppressed",
                    "task_id": "duplicate-task",
                }
            ],
        },
        "cancellation": {
            "outcome": "cancelled",
            "boundary": "application",
            "late_tool_effect": False,
            "evidence": [
                {
                    "id": "cancel-1",
                    "event": "cancellation_acknowledged",
                    "task_id": "cancel-task",
                },
                {
                    "id": "cancel-absent-1",
                    "event": "tool_effect_absent",
                    "task_id": "cancel-task",
                },
            ],
        },
        "reconnect_restart": {
            "outcome": "recovered",
            "boundary": "application",
            "evidence": [
                {
                    "id": "restart-1",
                    "event": "task_recovered",
                    "task_id": "restart-task",
                    "sender_result": "completed",
                }
            ],
        },
        "tls_binding": {
            "outcome": "verified",
            "boundary": "tls_identity_session",
            "evidence": [
                {
                    "id": "tls-rejected-1",
                    "event": "changed_binding_rejected",
                    "peer": "peer-1",
                },
                {
                    "id": "tls-accepted-1",
                    "event": "valid_binding_verified",
                    "peer": "peer-1",
                },
            ],
        },
    }
    runs = []
    for mode in ("source", "installed"):
        suffix = mode
        run_checks = copy.deepcopy(checks)
        for check in run_checks.values():
            for record in check["evidence"]:
                record["id"] += f"-{suffix}"
                if "task_id" in record:
                    record["task_id"] += f"-{suffix}"
        run = {
            "mode": mode,
            "version": "0.24.0",
            "topology": {
                "kind": "controlled-hosts",
                "endpoints": ["sender", "receiver"],
            },
            "checks": run_checks,
        }
        if mode == "source":
            run["commit"] = "a" * 40
        else:
            run["verified"] = True
        runs.append(run)
    return {"schema_version": 1, "run_id": "run-1", "runs": runs}


def test_acceptance_manifest_requires_correlated_task_tool_and_final_result():
    assert verify_manifest(valid_manifest()) == []


@pytest.mark.parametrize(
    ("event", "field", "value"),
    [
        ("receiver_tool", "receiver", "other-receiver"),
        ("sender_result", "sender", "other-sender"),
    ],
)
def test_acceptance_manifest_requires_correlated_task_participants(event, field, value):
    manifest = valid_manifest()
    records = manifest["runs"][0]["checks"]["task_reply"]["evidence"]
    next(record for record in records if record["event"] == event)[field] = value

    assert verify_manifest(manifest)


def test_acceptance_manifest_requires_source_and_installed_runs():
    manifest = valid_manifest()
    manifest["runs"].pop()

    assert verify_manifest(manifest)


def test_acceptance_manifest_rejects_collapsed_task_evidence_roles():
    manifest = valid_manifest()
    records = manifest["runs"][0]["checks"]["task_reply"]["evidence"]
    for record in records:
        record.update(
            event="sender_task",
            sender="sender",
            receiver="receiver",
            tool="file_create",
            result="completed",
        )

    assert verify_manifest(manifest)


def test_acceptance_manifest_requires_scenario_evidence_for_each_boundary():
    manifest = valid_manifest()
    manifest["runs"][0]["checks"]["unauthorized_peer"]["evidence"] = [
        {"id": "opaque-only"}
    ]

    assert verify_manifest(manifest)


@pytest.mark.parametrize("mutation", ["missing", "mismatched", "duplicate", "transport_only"])
def test_acceptance_manifest_rejects_incomplete_or_transport_only_positive_proof(mutation):
    manifest = valid_manifest()
    if mutation == "missing":
        manifest["runs"][0]["checks"]["task_reply"]["evidence"].pop()
    elif mutation == "mismatched":
        manifest["runs"][0]["checks"]["task_reply"]["evidence"][-1]["task_id"] = "other-task"
    elif mutation == "duplicate":
        manifest["runs"][0]["checks"]["task_reply"]["evidence"][-1]["id"] = "receiver-tool-source"
    else:
        manifest["runs"][0]["checks"]["task_reply"]["boundary"] = "transport_ping"
        manifest["runs"][0]["checks"]["task_reply"]["evidence"] = [{"id": "ping-1-source", "pong": True}]

    errors = verify_manifest(manifest)

    assert errors
