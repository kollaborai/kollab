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
            "evidence": [{"id": "unauthorized-1"}],
        },
        "revoked_peer": {
            "outcome": "rejected",
            "boundary": "receiver_authorization",
            "evidence": [{"id": "revoked-1"}],
        },
        "wrong_workspace": {
            "outcome": "rejected",
            "boundary": "receiver_authorization",
            "evidence": [{"id": "workspace-1"}],
        },
        "transport_replay": {
            "outcome": "rejected",
            "boundary": "transport_replay",
            "evidence": [{"id": "replay-1"}],
        },
        "application_duplicate": {
            "outcome": "suppressed",
            "boundary": "application_deduplication",
            "evidence": [{"id": "duplicate-1"}],
        },
        "cancellation": {
            "outcome": "cancelled",
            "boundary": "application",
            "late_tool_effect": False,
            "evidence": [{"id": "cancel-1"}],
        },
        "reconnect_restart": {
            "outcome": "recovered",
            "boundary": "application",
            "evidence": [{"id": "restart-1"}],
        },
        "tls_binding": {
            "outcome": "verified",
            "boundary": "tls_identity_session",
            "evidence": [{"id": "tls-1"}],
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
