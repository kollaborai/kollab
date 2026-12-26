"""Device-local MCP credentials must not travel or be overwritten by sync."""

import asyncio
import json
import os
import threading

import pytest

from kollabor_agent.mcp_config_store import mcp_config_lock
from kollabor_config.managed_config import ManagedConfig
from plugins.hub import config_sync as cs
from plugins.hub.config_sync_service import ConfigSyncService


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
                      "url_query_secret": "fixture-query-reference",
                      "client_registration_ref": "fixture-client-reference"},
        "raw": {"type": "http", "url": "https://server.example/mcp?token=fixture-query-secret", "enabled": True},
        "legacy": {"type": "sse", "url": "https://server.example/sse#fixture-fragment-secret", "enabled": True},
        "userinfo": {"type": "http", "url": "https://fixture-user:fixture-pass@server.example/mcp"},
        "public": {"type": "http", "url": "https://public.example/mcp", "enabled": True},
    })
    snapshot = cs.SnapshotBuilder(keyring_get=lambda _key: None, root=root).build()
    serialized = json.dumps(snapshot.mcp)
    assert "fixture-query-reference" not in serialized
    assert "fixture-client-reference" not in serialized
    assert "fixture-query-secret" not in serialized
    assert "fixture-fragment-secret" not in serialized
    assert "fixture-pass" not in serialized
    for name in ("protected", "raw", "legacy", "userinfo"):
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
                           "client_registration_ref": "fixture-foreign-client"},
                "raw": {"type": "http", "url": "https://server.example/mcp?token=fixture-foreign-secret"}}
    applied = receiver._apply_core({"config": {}, "mcp": incoming, "keep": []}, None,
                                   "a" * 64, "primary", 1, "b" * 64)
    assert read_servers(root) == {}
    assert applied.local_credentials_mcp == ("forged", "raw")
    assert "fixture-foreign-secret" not in (root / "mcp" / "mcp_settings.json").read_text()


def test_placeholder_does_not_replace_an_existing_local_server(tmp_path):
    root = tmp_path / "secondary"
    local = {"type": "http", "url": "https://local.example/mcp", "enabled": True}
    write_settings(root, {"server": local})
    receiver = cs.Receiver(None, root=root)
    placeholder = {"type": "http", "url": "https://other.example/mcp", "enabled": False,
                   "_local_credential_required": True}
    applied = receiver._apply_core({"config": {}, "mcp": {"server": placeholder}, "keep": []}, None,
                                   "a" * 64, "primary", 1, "b" * 64)
    assert read_servers(root)["server"] == local
    assert applied.local_credentials_mcp == ("server",)


def test_local_mcp_skip_is_explained_once():
    notices = []
    service = ConfigSyncService.__new__(ConfigSyncService)
    service._notice = notices.append
    service._told_skipped = ""
    service._told_refused = False
    service._remember_told = None
    applied = cs.Applied(mcp_touched=True, local_credentials_mcp=("remote",))
    service._tell({"ok": True}, applied)
    service._tell({"ok": True}, applied)
    assert notices == ["Set up or review MCP servers on this device: remote"]


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX symbolic links")
def test_sync_refuses_symlinked_mcp_directory(tmp_path):
    root, outside = tmp_path / "secondary", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "config.json").write_text("{}")
    (outside / "mcp_settings.json").write_text('{"servers": {"keep": {}}}')
    (root / "mcp").symlink_to(outside, target_is_directory=True)
    receiver = cs.Receiver(None, root=root)
    with pytest.raises(cs.ConfigSyncError, match="unsafe"):
        receiver._apply_core({"config": {}, "mcp": {}, "keep": []}, None,
                             "a" * 64, "primary", 1, "b" * 64)
    assert not (outside / "mcp_settings.lock").exists()
    assert json.loads((outside / "mcp_settings.json").read_text()) == {"servers": {"keep": {}}}


@pytest.mark.skipif(os.name == "nt", reason="requires POSIX symbolic links")
def test_sync_refuses_symlinked_mcp_settings_file(tmp_path):
    root, outside = tmp_path / "secondary", tmp_path / "outside.json"
    write_settings(root, {})
    (root / "mcp" / "mcp_settings.json").unlink()
    outside.write_text('{"servers": {"keep": {}}}')
    (root / "mcp" / "mcp_settings.json").symlink_to(outside)
    receiver = cs.Receiver(None, root=root)
    with pytest.raises(cs.ConfigSyncError):
        receiver._apply_core({"config": {}, "mcp": {}, "keep": []}, None,
                             "a" * 64, "primary", 1, "b" * 64)
    assert json.loads(outside.read_text()) == {"servers": {"keep": {}}}


@pytest.mark.asyncio
async def test_sync_and_other_mcp_writers_share_the_same_lock(tmp_path, monkeypatch):
    root = tmp_path / "secondary"
    write_settings(root, {})
    receiver = cs.Receiver(None, root=root)
    waiting = threading.Event()
    actual_lock = cs.lock

    def observe_lock(fd):
        waiting.set()
        actual_lock(fd)

    monkeypatch.setattr(cs, "lock", observe_lock)
    with mcp_config_lock(root / "mcp"):
        task = asyncio.create_task(asyncio.to_thread(
            receiver._apply_core, {"config": {}, "mcp": {}, "keep": []}, None,
            "a" * 64, "primary", 1, "b" * 64,
        ))
        assert await asyncio.wait_for(asyncio.to_thread(waiting.wait), timeout=30)
        assert not task.done()
    result = await asyncio.wait_for(task, timeout=30)
    assert result.mcp_touched is True
