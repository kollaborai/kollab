"""Issue #2076: daemon attach failures release their Unix socket."""

import asyncio
import tempfile
from pathlib import Path

import pytest
from kollabor_engine.daemon_pool import DaemonHandle


@pytest.mark.asyncio
async def test_failed_attach_closes_and_awaits_its_socket_writer():
    async def daemon(reader, writer):
        await reader.readline()
        writer.write(b'{"type":"refuse","msg":"not ready"}\n')
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    socket_path = str(Path(tempfile.mkdtemp(dir="/tmp")) / "refused.sock")
    server = await asyncio.start_unix_server(daemon, socket_path)
    handle = DaemonHandle("issue-2076", "refused", launcher=None)
    try:
        with pytest.raises(RuntimeError, match="refused attach"):
            await handle.connect(socket_path)

        assert handle._writer is not None
        assert handle._writer.is_closing()
        await handle._writer.wait_closed()
    finally:
        if handle._writer is not None and not handle._writer.is_closing():
            handle._writer.close()
            await handle._writer.wait_closed()
        server.close()
        await server.wait_closed()
