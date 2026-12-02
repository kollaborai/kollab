"""Regression coverage for oversized daemon RPC replies (#1161)."""

import asyncio
import json
import os
import tempfile

import pytest
from kollabor_engine.daemon_pool import DaemonHandle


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
