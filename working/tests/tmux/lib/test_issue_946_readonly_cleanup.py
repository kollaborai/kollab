"""Cleanup cannot acquire deletion authority from shared Hub presence data."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from cleanup_hub import cleanup_test_hub, project_socket_key


def layout(tmp_path):
    home = tmp_path / "home"
    project = home / "project"
    project.mkdir(parents=True)
    socket_root = tmp_path / "sockets"
    socket_dir = socket_root / project_socket_key(project)
    return home, project, socket_root, socket_dir


@pytest.mark.parametrize("payload", [None, [], {}, {"pid": 4321, "start_token": "old"}])
def test_presence_contents_are_never_read_or_used_to_delete(tmp_path, payload):
    home, project, socket_root, socket_dir = layout(tmp_path)
    presence = socket_dir / "presence"
    presence.mkdir(parents=True)
    record = presence / "agent.json"
    record.write_text(json.dumps(payload))

    with patch.object(Path, "read_text", side_effect=AssertionError("read presence")):
        assert cleanup_test_hub(home, project, socket_root) is False
    assert record.exists()


def test_absent_pid_cannot_authorize_deleting_a_bound_socket(tmp_path):
    home, project, _, _ = layout(tmp_path)
    # Keep the Unix path short, regardless of the pytest temp directory's depth.
    with tempfile.TemporaryDirectory(prefix="kr-") as runtime_directory, socket.socket(
        socket.AF_UNIX
    ) as owner:
        socket_root = Path(runtime_directory)
        socket_dir = socket_root / project_socket_key(project)
        presence = socket_dir / "presence"
        presence.mkdir(parents=True)
        sock_path = socket_dir / "agent.sock"
        owner.bind(str(sock_path))
        record = presence / "agent.json"
        record.write_text(json.dumps({
            "pid": 4321, "start_token": "old", "socket_path": str(sock_path),
        }))
        # An absent PID claimed by JSON says nothing about who owns this socket.
        with patch.object(Path, "read_text", autospec=True) as read:
            def contents(path, *args, **kwargs):
                if str(path).startswith("/proc/"):
                    raise FileNotFoundError(str(path))
                return record_contents

            record_contents = record.read_bytes().decode()
            read.side_effect = contents
            assert cleanup_test_hub(home, project, socket_root) is False
        assert sock_path.exists()
        assert record.exists()


def test_empty_shared_directories_are_not_removed(tmp_path):
    home, project, socket_root, socket_dir = layout(tmp_path)
    presence = socket_dir / "presence"
    presence.mkdir(parents=True)
    assert cleanup_test_hub(home, project, socket_root) is False
    assert presence.is_dir()


def test_symlinked_home_ancestor_never_authorizes_discard(tmp_path):
    home, project, socket_root, socket_dir = layout(tmp_path)
    presence = (
        home / ".kollab" / "projects"
        / str(project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")
        / "hub" / "presence"
    )
    presence.mkdir(parents=True)
    socket_dir.mkdir(parents=True)
    record = presence / "agent.json"
    record.write_text(json.dumps({
        "pid": 4321, "start_token": "old", "socket_path": str(socket_dir / "gone.sock"),
    }))
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    read_text = Path.read_text

    def absent_pid(path, *args, **kwargs):
        if str(path).startswith("/proc/"):
            raise FileNotFoundError(str(path))
        return read_text(path, *args, **kwargs)

    with patch.object(Path, "read_text", absent_pid):
        assert cleanup_test_hub(alias / "home", project, socket_root) is False
    assert record.exists()


def test_home_presence_is_preserved_when_socket_root_is_absent(tmp_path):
    home, project, socket_root, _ = layout(tmp_path)
    presence = (
        home / ".kollab" / "projects"
        / str(project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")
        / "hub" / "presence"
    )
    presence.mkdir(parents=True)
    (presence / "agent.json").write_text("[]")
    assert cleanup_test_hub(home, project, socket_root) is False


def test_global_hub_presence_is_preserved_when_socket_root_is_absent(tmp_path):
    home, project, socket_root, _ = layout(tmp_path)
    presence = home / ".kollab" / "hub" / "presence"
    presence.mkdir(parents=True)
    (presence / "agent.json").write_text(
        json.dumps({"socket_path": "/tmp/kollabor-hub/agent.sock"})
    )
    assert cleanup_test_hub(home, project, socket_root) is False


def test_home_without_hub_state_can_be_discarded(tmp_path):
    home, project, socket_root, _ = layout(tmp_path)
    assert cleanup_test_hub(home, project, socket_root) is True


@pytest.mark.parametrize("component", ["home", "state", "runtime", "project-key"])
def test_symlinks_preserve_home_even_without_records(tmp_path, component):
    home, project, socket_root, socket_dir = layout(tmp_path)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    if component == "home":
        home = tmp_path / "alias"
        home.symlink_to(project.parent, target_is_directory=True)
    elif component == "state":
        (home / ".kollab").symlink_to(foreign, target_is_directory=True)
    elif component == "runtime":
        socket_root.symlink_to(foreign, target_is_directory=True)
    else:
        socket_root.mkdir()
        socket_dir.symlink_to(foreign, target_is_directory=True)
    assert cleanup_test_hub(home, project, socket_root) is False
    assert foreign.is_dir()


def test_socket_root_parent_symlink_preserves_external_empty_directory(tmp_path):
    home, project, _, _ = layout(tmp_path)
    foreign = tmp_path / "foreign"
    socket_root = foreign / "sockets"
    presence = socket_root / project_socket_key(project) / "presence"
    presence.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(foreign, target_is_directory=True)
    assert cleanup_test_hub(home, project, alias / "sockets") is False
    assert presence.is_dir()
