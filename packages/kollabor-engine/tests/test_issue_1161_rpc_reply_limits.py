"""Regression coverage for oversized daemon RPC replies (#1161)."""

import asyncio
import json
import os
import tempfile
from types import SimpleNamespace

import pytest
from kollabor_engine.daemon_pool import DaemonHandle

from kollabor_rpc import RpcServer


@pytest.mark.asyncio
async def test_oversized_rpc_reply_log_names_method_and_request_id(monkeypatch, caplog):
    import kollabor_rpc.transport

    monkeypatch.setattr(kollabor_rpc.transport, "LARGE_BUFFER_LIMIT", 1024)
    asked = []

    async def daemon(reader, writer):
        await reader.readline()
        writer.write(b'{"type": "attach_ack"}\n')
        await writer.drain()
        request = json.loads(await reader.readline())
        asked.append(request)
        reply = {
            "action": "rpc_reply",
            "request_id": request["request_id"],
            "result": {"messages": "x" * 4096},
        }
        writer.write((json.dumps(reply) + "\n").encode())
        await writer.drain()
        await reader.read()

    path = os.path.join(tempfile.mkdtemp(dir="/tmp"), "issue-1161.sock")
    server = await asyncio.start_unix_server(daemon, path)
    handle = DaemonHandle("s1161", "issue-1161", launcher=None)
    handle.pid = os.getpid()
    try:
        await handle.connect(path)
        with caplog.at_level("WARNING", logger="kollabor_engine.daemon_pool"):
            with pytest.raises(Exception, match="frame limit"):
                await handle.rpc.call("state.get_conversation", {}, timeout=5)
        warning = next(
            record.getMessage()
            for record in caplog.records
            if "oversized rpc reply" in record.getMessage()
        )
        assert "state.get_conversation" in warning
        assert asked[0]["request_id"] in warning
    finally:
        handle._closed = True
        handle._read_task.cancel()
        server.close()


@pytest.mark.asyncio
async def test_large_conversation_rpc_result_is_paged_and_reassembled(monkeypatch):
    import kollabor.state.handlers as state_handlers
    from kollabor.state.remote import RemoteStateService

    monkeypatch.setattr(
        state_handlers, "CONVERSATION_RPC_PAGE_BYTES", 512, raising=False
    )
    monkeypatch.setattr(
        state_handlers, "CONVERSATION_RPC_PAGE_THRESHOLD_BYTES", 256, raising=False
    )
    content = "data:image/png;base64," + "é/" * 800
    snapshot = {
        "messages": [{"role": "assistant", "content": content}],
        "session_id": "session-1161",
        "started_at": "",
        "message_count": 1,
        "metadata": {},
        "since": None,
        "anchor": "anchor",
    }

    class State:
        async def get_conversation(self, **kwargs):
            return SimpleNamespace(to_dict=lambda: snapshot)

    rpc_server = RpcServer()
    state_handlers.register_state_handlers(rpc_server, State())

    class LocalRpc:
        calls = 0

        async def call(self, method, params, *, timeout):
            self.calls += 1
            reply = await rpc_server.handle_wire(
                {
                    "action": "rpc_request",
                    "request_id": str(self.calls),
                    "method": method,
                    "params": params,
                }
            )
            wire_size = len(json.dumps(reply).encode("utf-8"))
            assert wire_size < 1024
            if reply.get("error"):
                raise RuntimeError(reply["error"])
            return reply.get("result")

    rpc = LocalRpc()
    result = await RemoteStateService(rpc).get_conversation()

    assert result.messages[0].content == content
    assert rpc.calls > 1
