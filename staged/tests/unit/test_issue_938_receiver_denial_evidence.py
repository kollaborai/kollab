import runpy

import pytest

from scripts.relay.verify_agent_acceptance import verify_manifest


@pytest.mark.parametrize("check_name", ("unauthorized_peer", "revoked_peer", "wrong_workspace"))
def test_receiver_denial_requires_no_task_or_tool_effect_evidence(check_name):
    valid_manifest = runpy.run_path("tests/unit/test_issue_938_network_acceptance.py")[
        "valid_manifest"
    ]
    manifest = valid_manifest()
    for run in manifest["runs"]:
        evidence = run["checks"][check_name]["evidence"]
        evidence[:] = [record for record in evidence if record["event"] != "receiver_no_effect"]

    assert verify_manifest(manifest)


@pytest.mark.parametrize("field", ("task_effect", "tool_effect"))
def test_receiver_denial_requires_explicit_false_effect_flags(field):
    valid_manifest = runpy.run_path("tests/unit/test_issue_938_network_acceptance.py")[
        "valid_manifest"
    ]
    manifest = valid_manifest()
    evidence = manifest["runs"][0]["checks"]["unauthorized_peer"]["evidence"]
    no_effect = next(record for record in evidence if record["event"] == "receiver_no_effect")
    no_effect[field] = 0  # JSON numbers must not stand in for the boolean false.

    assert verify_manifest(manifest)
