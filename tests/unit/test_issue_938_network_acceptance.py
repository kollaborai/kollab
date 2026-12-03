import pytest

from scripts.relay.verify_agent_acceptance import verify_manifest


def valid_manifest():
    evidence = {
        "schema_version": 1,
        "run_id": "run-1",
        "source": {"commit": "a" * 40, "version": "0.24.0"},
        "installed": {"verified": True, "version": "0.24.0"},
        "topology": {
            "kind": "controlled-hosts",
            "endpoints": ["sender", "receiver"],
        },
        "checks": {
            "task_reply": {
                "outcome": "passed",
                "boundary": "application",
                "evidence": [
                    {
                        "id": "sender-task",
                        "task_id": "task-1",
                        "sender": "sender",
                        "receiver": "receiver",
                    },
                    {
                        "id": "receiver-tool",
                        "task_id": "task-1",
                        "tool": "file_create",
                        "receiver": "receiver",
                    },
                    {
                        "id": "sender-result",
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
        },
    }
    return evidence


def test_acceptance_manifest_requires_correlated_task_tool_and_final_result():
    assert verify_manifest(valid_manifest()) == []


@pytest.mark.parametrize("mutation", ["missing", "mismatched", "duplicate", "transport_only"])
def test_acceptance_manifest_rejects_incomplete_or_transport_only_positive_proof(mutation):
    manifest = valid_manifest()
    if mutation == "missing":
        manifest["checks"]["task_reply"]["evidence"].pop()
    elif mutation == "mismatched":
        manifest["checks"]["task_reply"]["evidence"][-1]["task_id"] = "other-task"
    elif mutation == "duplicate":
        manifest["checks"]["task_reply"]["evidence"][-1]["id"] = "receiver-tool"
    else:
        manifest["checks"]["task_reply"]["boundary"] = "transport_ping"
        manifest["checks"]["task_reply"]["evidence"] = [{"id": "ping-1", "pong": True}]

    errors = verify_manifest(manifest)

    assert errors
