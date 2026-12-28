"""Hub socket roots isolate local user accounts."""

import os
from pathlib import Path

import pytest

from kollabor_config import hub_paths
from plugins.hub import presence

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX user IDs")


@pytest.mark.parametrize("channel", ["stable", "dev"])
def test_different_users_get_short_distinct_roots(monkeypatch, channel):
    monkeypatch.delenv("KOLLAB_HUB_SOCKET_ROOT", raising=False)
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", channel)
    monkeypatch.setattr(os, "getuid", lambda: 1001)
    first = hub_paths.hub_socket_root()
    monkeypatch.setattr(os, "getuid", lambda: 1002)
    second = hub_paths.hub_socket_root()
    assert first != second
    assert len(os.fsencode(first / ("a" * 12) / ("b" * 32 + ".sock"))) < 104


def test_foreign_owned_root_is_refused(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(presence, "SOCKET_DIR_ROOT", root)
    monkeypatch.setattr("plugins.hub.project_scope.is_project_scoped", lambda: False)
    monkeypatch.setattr(os, "getuid", lambda: root.stat().st_uid + 1)
    with pytest.raises(RuntimeError, match="owned by uid"):
        presence.get_socket_dir()


def test_override_is_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_HUB_SOCKET_ROOT", str(tmp_path))
    assert hub_paths.hub_socket_root() == Path(tmp_path)
