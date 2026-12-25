import runpy

from scripts.relay.verify_agent_acceptance import verify_manifest


def test_acceptance_manifest_rejects_boolean_schema_version():
    valid_manifest = runpy.run_path("tests/unit/test_issue_938_network_acceptance.py")[
        "valid_manifest"
    ]
    manifest = valid_manifest()
    manifest["schema_version"] = True

    errors = verify_manifest(manifest)

    assert "manifest: schema_version must be 1" in errors
