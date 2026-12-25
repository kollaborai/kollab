"""Regressions for replaced and unresponsive Hub sockets (#1796)."""

import asyncio
import json
import os
import socket
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor.cli import _handle_cli_hub
from plugins.hub.messenger import AgentSocketServer


def _server(socket_dir: Path, name: str) -> AgentSocketServer:
    return AgentSocketServer(
        agent_id=name,
        on_message=lambda *_args, **_kwargs: None,
        socket_name=name,
    )


@pytest.mark.skipif(os.name == "nt", reason="requires Unix domain sockets")
@pytest.mark.asyncio
async def test_replaced_socket_is_rebound_without_unlinking_a_live_listener(
    tmp_path, monkeypatch
):
    from plugins.hub import messenger

    socket_dir = Path(tempfile.mkdtemp(prefix="k1796-", dir="/tmp"))
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: socket_dir)
    owner = _server(socket_dir, "lapis")
    await owner.start()

    owner.socket_path.unlink()
    replacement = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    replacement.bind(str(owner.socket_path))
    replacement.close()

    assert not owner.socket_path_matches_bound_socket()
    await owner.reconnect_if_socket_path_changed()
    # Linux reuses freed inode numbers, so the rebound socket may get the old one back.
    # The connect below proves the rebind: the replacement socket was closed and accepts nothing.

    reader, writer = await asyncio.open_unix_connection(str(owner.socket_path))
    writer.close()
    await writer.wait_closed()
    await owner.stop()


@pytest.mark.skipif(os.name == "nt", reason="requires Unix domain sockets")
@pytest.mark.asyncio
async def test_heartbeat_rebinds_a_replaced_socket(tmp_path, monkeypatch):
    from plugins.hub import messenger
    from plugins.hub.plugin import HubPlugin

    socket_dir = Path(tempfile.mkdtemp(prefix="k1796-hb-", dir="/tmp"))
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: socket_dir)
    server = _server(socket_dir, "lapis")
    await server.start()

    server.socket_path.unlink()
    replacement = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    replacement.bind(str(server.socket_path))
    replacement.close()

    plugin = HubPlugin()
    plugin._identity = SimpleNamespace(
        session_log="session",
        is_coordinator=False,
        identity="lapis",
        socket_path=str(server.socket_path),
    )
    plugin._presence = SimpleNamespace(
        heartbeat=lambda: None,
        discover_agents_async=_no_agents,
        get_roster_summary=lambda: {},
    )
    plugin._socket_server = server
    plugin._refresh_presence_model = lambda: None
    plugin._publish_state_snapshot = lambda: None

    sleep_count = 0

    async def one_heartbeat(_interval):
        nonlocal sleep_count
        sleep_count += 1
        if sleep_count > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", one_heartbeat)
    try:
        await plugin._heartbeat_loop(1)
        reader, writer = await asyncio.open_unix_connection(str(server.socket_path))
        writer.close()
        await writer.wait_closed()
    finally:
        await server.stop()


async def _no_agents():
    return None


@pytest.mark.skipif(os.name == "nt", reason="requires Unix domain sockets")
@pytest.mark.asyncio
async def test_start_does_not_unlink_an_existing_live_listener(tmp_path, monkeypatch):
    from plugins.hub import messenger

    socket_dir = Path(tempfile.mkdtemp(prefix="k1796-", dir="/tmp"))
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: socket_dir)
    first = _server(socket_dir, "lapis")
    second = _server(socket_dir, "lapis")
    await first.start()
    first_inode = first.socket_path.stat().st_ino

    with pytest.raises(RuntimeError, match="already accepting connections"):
        await second.start()

    assert first.socket_path.stat().st_ino == first_inode
    reader, writer = await asyncio.open_unix_connection(str(first.socket_path))
    writer.close()
    await writer.wait_closed()
    await first.stop()


@pytest.mark.skipif(os.name == "nt", reason="requires Unix domain sockets")
def test_cli_status_marks_a_live_process_with_a_refused_socket_unreachable(
    tmp_path, monkeypatch, capsys
):
    from plugins.hub import presence

    socket_path = Path(tempfile.mkdtemp(prefix="k1796-", dir="/tmp")) / "dead.sock"
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(str(socket_path))
    dead.close()
    (tmp_path / "lapis.json").write_text(
        json.dumps(
            {
                "identity": "lapis",
                "pid": os.getpid(),
                "last_heartbeat": time.time(),
                "socket_path": str(socket_path),
            }
        )
    )
    monkeypatch.setattr(presence, "get_presence_dir", lambda: tmp_path)

    asyncio.run(_handle_cli_hub(["status"]))

    output = capsys.readouterr().out
    assert "lapis" in output
    assert "unreachable" in output
    assert "idle" not in output
