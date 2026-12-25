"""The real local attach propagates the daemon image into recovery RPCs."""

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.daemon_pool import DaemonHandle

import plugins.hub.messenger as messenger
from kollabor.state.handlers import register_state_handlers
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap

IMAGE = "a" * 12
OPERATION = "b" * 32
ENDPOINT = "e" * 64
CALLBACK = "https://callback.example/mcp/return"


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="This test uses Unix peer credentials")
@pytest.mark.parametrize("handler_image", [IMAGE, "c" * 12])
async def test_attach_binds_fenced_calls_to_daemon_image(monkeypatch, handler_image):
    directory = Path(tempfile.mkdtemp(prefix="k3467-image-", dir="/tmp"))
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: directory)
    state = SimpleNamespace(
        begin_fenced_remote_mcp_authorization=AsyncMock(return_value={
            "status": "connected", "attempt_id": OPERATION,
        }),
        abandon_fenced_remote_mcp_authorization=AsyncMock(),
        fenced_mcp_server_identity=AsyncMock(return_value=ENDPOINT),
        fenced_mcp_recovery_scope=AsyncMock(return_value="1:2"),
        complete_fenced_remote_mcp_authorization=AsyncMock(return_value={"status": "connected"}),
    )
    rpc = RpcServer()
    register_state_handlers(rpc, state, daemon_image=handler_image)
    server = messenger.AgentSocketServer(agent_id=IMAGE, on_message=None, socket_name="agent")
    server._display_tap = DisplayTap(history_size=10)
    server._rpc_server = rpc
    handle = DaemonHandle("session", "fixture", None)
    try:
        path = await server.start()
        await handle.connect(str(path))
        if handler_image == IMAGE:
            result = await handle.state.begin_fenced_remote_mcp_authorization(
                "fixture", CALLBACK, OPERATION, ENDPOINT, "1:2"
            )
            assert result["daemon_image_confirmed"] == IMAGE
            await handle.state.abandon_fenced_remote_mcp_authorization("fixture", OPERATION)
            state.begin_fenced_remote_mcp_authorization.assert_awaited_once_with(
                "fixture", CALLBACK, OPERATION, ENDPOINT, "1:2"
            )
            state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with("fixture", OPERATION)
        else:
            with pytest.raises(ValueError):
                await handle.state.begin_fenced_remote_mcp_authorization(
                    "fixture", CALLBACK, OPERATION, ENDPOINT, "1:2"
                )
            with pytest.raises(ValueError):
                await handle.state.abandon_fenced_remote_mcp_authorization("fixture", OPERATION)
            state.begin_fenced_remote_mcp_authorization.assert_not_awaited()
            state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()
    finally:
        await handle.close(stop_process=False)
        await server.stop()
        directory.rmdir()
