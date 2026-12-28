"""Path canonicalization during network-daemon polling must not block the loop."""

import asyncio
import threading
from unittest.mock import AsyncMock

import pytest
from kollabor_engine import hub_bridge

from plugins.hub.messenger import AgentMessenger


@pytest.mark.asyncio
async def test_network_daemon_workspace_resolution_stays_off_loop(monkeypatch, tmp_path):
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []
    workspace = str(tmp_path)
    original_realpath = hub_bridge.os.path.realpath

    def slow_realpath(path, *args, **kwargs):
        if str(path) == workspace:
            threading.Event().wait(0.08)
            observed.append(canary.is_set() and threading.get_ident() != loop_thread)
        return original_realpath(path, *args, **kwargs)

    monkeypatch.setattr(hub_bridge.os.path, "realpath", slow_realpath)
    monkeypatch.setattr(
        AgentMessenger, "request_network_status", AsyncMock(return_value=None)
    )
    asyncio.get_running_loop().call_later(0.01, canary.set)
    sessions = [
        {
            "workspace": workspace,
            "session_id": "session",
            "daemon_pid": 123,
            "socket_path": "/tmp/unused.sock",
        }
    ]
    async for _row, _status in hub_bridge.network_daemons(sessions=sessions):
        pytest.fail("unexpected network status")
    assert observed and all(observed), "workspace canonicalization blocked the event loop"
