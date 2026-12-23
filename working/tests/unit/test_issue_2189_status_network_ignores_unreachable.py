"""Regression coverage for network status agent selection (#2189)."""

import asyncio
import json
import os
import socket
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kollabor.cli import _handle_cli_hub


def _presence(path: Path, identity: str, *, is_coordinator: bool = False) -> None:
    (path / f"{identity}.json").write_text(
        json.dumps(
            {
                "identity": identity,
                "pid": os.getpid(),
                "last_heartbeat": __import__("time").time(),
                "socket_path": str(path / f"{identity}.sock"),
                "is_coordinator": is_coordinator,
            }
        )
    )


def test_status_network_uses_reachable_agent_before_unreachable_coordinator(
    tmp_path, capsys, monkeypatch
):
    _presence(tmp_path, "a-coordinator", is_coordinator=True)
    _presence(tmp_path, "z-reachable")

    real_connect = socket.socket.connect

    def probe_connect(sock, path):
        if path.endswith("a-coordinator.sock"):
            raise OSError("coordinator socket is unreachable")
        if path.endswith("z-reachable.sock"):
            return None
        return real_connect(sock, path)

    monkeypatch.setattr(socket.socket, "connect", probe_connect)
    request_network_status = AsyncMock(
        return_value={
            "type": "network_status",
            "network": "healthy network",
            "device": "local",
            "trust": "open",
            "agents": [],
        }
    )

    with patch("plugins.hub.presence.get_presence_dir", return_value=tmp_path), patch(
        "plugins.hub.messenger.AgentMessenger.request_network_status",
        request_network_status,
    ), patch(
        "plugins.hub.messenger.AgentMessenger.request_health_status",
        AsyncMock(return_value=None),
    ):
        asyncio.run(_handle_cli_hub(["status"]))

    request_network_status.assert_awaited_once_with(str(tmp_path / "z-reachable.sock"))
    assert "network: healthy network" in capsys.readouterr().out
