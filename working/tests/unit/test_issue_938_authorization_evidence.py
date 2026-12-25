import runpy

import pytest

from scripts.relay.verify_agent_acceptance import verify_manifest


@pytest.mark.parametrize("missing_mode", ("source", "installed", "both"))
def test_task_reply_requires_correlated_human_authorization_grant(missing_mode):
    valid_manifest = runpy.run_path("tests/unit/test_issue_938_network_acceptance.py")[
        "valid_manifest"
    ]
    manifest = valid_manifest()

    for run in manifest["runs"]:
        if missing_mode == "both" or run["mode"] == missing_mode:
            evidence = run["checks"]["task_reply"]["evidence"]
            evidence[:] = [
                record for record in evidence if record.get("event") != "authorization_grant"
            ]

    assert verify_manifest(manifest)


@pytest.mark.parametrize("mismatched_mode", ("source", "installed", "both"))
def test_task_reply_rejects_authorization_grant_from_another_sender(mismatched_mode):
    valid_manifest = runpy.run_path("tests/unit/test_issue_938_network_acceptance.py")[
        "valid_manifest"
    ]
    manifest = valid_manifest()

    for run in manifest["runs"]:
        if mismatched_mode == "both" or run["mode"] == mismatched_mode:
            evidence = run["checks"]["task_reply"]["evidence"]
            grant = next(record for record in evidence if record.get("event") == "authorization_grant")
            grant["sender"] = "different-peer"

    assert verify_manifest(manifest)
