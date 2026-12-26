"""Private Hub roots isolate presence discovery for scratch stacks."""

import json
import os
import time

import pytest
from kollabor_engine.hub_bridge import HubBridge

from kollabor_config.hub_paths import hub_socket_root


def test_override_is_used_without_creating_it(monkeypatch, tmp_path):
    root = tmp_path / "private hub"
    monkeypatch.setenv("KOLLAB_HUB_SOCKET_ROOT", str(root))
    assert hub_socket_root() == root
    assert not root.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX shared presence layout")
def test_agent_list_is_limited_to_the_selected_root(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("KOLLAB_PROJECT_ROOT", str(tmp_path / "project"))
    for name in ("private", "other"):
        directory = tmp_path / name / "0123456789ab"
        directory.mkdir(parents=True, mode=0o700)
        (tmp_path / name).chmod(0o700)
        (directory / f"{name}.json").write_text(json.dumps({
            "agent_id": name, "pid": os.getpid(), "last_heartbeat": time.time(),
        }))
    bridge = HubBridge()
    for name in ("private", "other", "private"):
        monkeypatch.setenv("KOLLAB_HUB_SOCKET_ROOT", str(tmp_path / name))
        assert [agent["agent_id"] for agent in bridge.get_agents(use_cache=False)] == [name]


def test_empty_override_keeps_default(monkeypatch):
    monkeypatch.delenv("KOLLAB_HUB_SOCKET_ROOT", raising=False)
    expected = hub_socket_root()
    monkeypatch.setenv("KOLLAB_HUB_SOCKET_ROOT", "")
    assert hub_socket_root() == expected
