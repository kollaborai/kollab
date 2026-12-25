"""Device-local MCP credentials must not travel or be overwritten by sync."""

import json

from kollabor_config.managed_config import ManagedConfig
from plugins.hub import config_sync as cs


def write_settings(root, servers):
    (root / "mcp").mkdir(parents=True, exist_ok=True)
    (root / "mcp" / "mcp_settings.json").write_text(json.dumps({"servers": servers}))
    (root / "config.json").write_text("{}")


def read_servers(root):
    return json.loads((root / "mcp" / "mcp_settings.json").read_text())["servers"]


def test_snapshot_omits_device_local_credentials_and_disables_placeholders(tmp_path):
    root = tmp_path / "primary"
    write_settings(root, {
        "protected": {"type": "http", "url": "https://server.example/mcp", "enabled": True,
                      "url_query_secret": "fixture-query-reference", "client_registration_ref": "fixture-client-reference"},
        "raw": {"type": "http", "url": "https://server.example/mcp?token=fixture-query-secret", "enabled": True},
        "public": {"type": "http", "url": "https://public.example/mcp", "enabled": True},
    })
    snapshot = cs.SnapshotBuilder(keyring_get=lambda _key: None, root=root).build()
    serialized = json.dumps(snapshot.mcp)
    assert "fixture-query-reference" not in serialized
    assert "fixture-client-reference" not in serialized
    assert "fixture-query-secret" not in serialized
    for name in ("protected", "raw"):
        assert snapshot.mcp[name]["enabled"] is False
        assert snapshot.mcp[name]["_local_credential_required"] is True
    assert snapshot.mcp["public"]["enabled"] is True


def test_receiver_preserves_local_credentials_on_update_or_removal(tmp_path):
    root = tmp_path / "secondary"
    local = {"type": "http", "url": "https://local.example/mcp", "enabled": True,
             "url_query_secret": "fixture-local-query", "client_registration_ref": "fixture-local-client"}
    write_settings(root, {"protected": local})
    receiver = cs.Receiver(None, root=root)
    incoming = {"protected": {"type": "http", "url": "https://new.example/mcp", "enabled": True},
                "remote": {"type": "http", "url": "https://remote.example/mcp", "enabled": False,
                           "_local_credential_required": True}}
    applied = receiver._apply_core({"config": {}, "mcp": incoming, "keep": []}, None,
                                   "a" * 64, "primary", 1, "b" * 64)
    assert read_servers(root)["protected"] == local
    assert "remote" not in read_servers(root)
    assert applied.local_credentials_mcp == ("protected", "remote")
    record = ManagedConfig(primary_key="a" * 64, primary_name="primary", mcp_servers=("protected",))
    receiver._apply_core({"config": {}, "mcp": {}, "keep": []}, record,
                         "a" * 64, "primary", 2, "c" * 64)
    assert read_servers(root)["protected"] == local


def test_receiver_refuses_incoming_private_references(tmp_path):
    root = tmp_path / "secondary"
    write_settings(root, {})
    receiver = cs.Receiver(None, root=root)
    incoming = {"forged": {"type": "http", "url": "https://server.example/mcp", "enabled": True,
                           "client_registration_ref": "fixture-foreign-client"}}
    applied = receiver._apply_core({"config": {}, "mcp": incoming, "keep": []}, None,
                                   "a" * 64, "primary", 1, "b" * 64)
    assert read_servers(root) == {}
    assert applied.local_credentials_mcp == ("forged",)
