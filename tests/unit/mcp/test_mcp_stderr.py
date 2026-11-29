"""Real-pipe regression tests for MCP server diagnostics."""

import asyncio
import logging
import subprocess
import sys

import pytest

from kollabor_agent.mcp_integration import (
    MCPRequestInterruptedError,
    MCPRequestTimeoutError,
    MCPServerConnection,
)


def test_noisy_server_does_not_block_concurrent_requests(tmp_path):
    server = tmp_path / "noisy_server.py"
    server.write_text(
        "import json, sys\n"
        "requests = []\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    requests.append(request)\n"
        "    if len(requests) == 2:\n"
        "        for request in reversed(requests):\n"
        "            sys.stderr.buffer.write(b'x' * 1048576)\n"
        "            sys.stderr.buffer.flush()\n"
        "            print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': request['id']}), flush=True)\n",
        encoding="utf-8",
    )

    async def run():
        command = subprocess.list2cmdline([sys.executable, "-u", str(server)])
        connection = MCPServerConnection("noisy", command, request_timeout=10)
        assert await connection.connect()
        tasks = [
            asyncio.create_task(
                connection._send_request({"id": str(i), "method": "test"})
            )
            for i in range(2)
        ]
        try:
            done, _ = await asyncio.wait(tasks, timeout=3)
            assert len(done) == 2, "stderr backpressure blocked responses"
            assert [task.result()["result"] for task in tasks] == ["0", "1"]
        finally:
            await asyncio.gather(*tasks, return_exceptions=True)
            await connection.close()

    asyncio.run(run())


def test_noisy_startup_can_initialize(tmp_path):
    server = tmp_path / "starting_server.py"
    server.write_text(
        "import json, sys\n"
        "sys.stderr.buffer.write(b'x' * 1048576)\n"
        "sys.stderr.buffer.flush()\n"
        "request = json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {}}), flush=True)\n"
        "sys.stdin.readline()\n",
        encoding="utf-8",
    )

    async def run():
        command = subprocess.list2cmdline([sys.executable, "-u", str(server)])
        connection = MCPServerConnection("starting", command, startup_timeout=5)
        assert await connection.connect()
        process = connection.process
        try:
            assert await connection.initialize()
        finally:
            await connection.close()
        assert process is not None and process.returncode is not None

    asyncio.run(run())


def test_noisy_startup_failure_does_not_log_payload(tmp_path, caplog):
    server = tmp_path / "failed_server.py"
    server.write_text(
        "import sys\n"
        "sys.stdin.readline()\n"
        "sys.stderr.buffer.write(b'x' * 1048576 + b'SECRET-DIAGNOSTIC')\n"
        "sys.stderr.buffer.flush()\n",
        encoding="utf-8",
    )

    async def run():
        command = subprocess.list2cmdline([sys.executable, "-u", str(server)])
        connection = MCPServerConnection("failed", command, startup_timeout=5)
        assert await connection.connect()
        process = connection.process
        try:
            assert not await connection.initialize()
            assert process is not None
            await asyncio.wait_for(process.wait(), timeout=5)
        finally:
            await connection.close()
        assert process.returncode is not None

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert "SECRET-DIAGNOSTIC" not in caplog.text
    assert "emitted 1048593 diagnostic bytes (content omitted)" in caplog.text


def test_failed_startup_logs_exit_when_connection_drops_before_reap(
    tmp_path, caplog, monkeypatch
):
    server = tmp_path / "late_exit_server.py"
    server.write_text(
        "import sys\n"
        "sys.stdin.read()\n"
        "sys.stderr.buffer.write(b'x' * 1048576 + b'SECRET-DIAGNOSTIC')\n"
        "sys.stderr.buffer.flush()\n",
        encoding="utf-8",
    )
    connection = None

    async def connection_dropped(_request, *, timeout):
        assert timeout == 5
        assert connection is not None and connection.process is not None
        # The server exits only after its stdin closes. Closing it on the next loop
        # turn means the connection drops before the child is reaped.
        asyncio.get_running_loop().call_soon(connection.process.stdin.close)
        raise MCPRequestInterruptedError("the MCP server closed its output stream")

    async def run():
        nonlocal connection
        connection = MCPServerConnection(
            "late-exit",
            subprocess.list2cmdline([sys.executable, "-u", str(server)]),
            startup_timeout=5,
        )
        monkeypatch.setattr(connection, "_send_request", connection_dropped)
        assert await connection.connect()
        process = connection.process
        try:
            assert not await connection.initialize()
            assert process is not None
            await asyncio.wait_for(process.wait(), timeout=5)
        finally:
            await connection.close()
        assert process.returncode is not None

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert "SECRET-DIAGNOSTIC" not in caplog.text
    assert "emitted 1048593 diagnostic bytes (content omitted)" in caplog.text


def test_close_during_startup_does_not_report_its_own_exit(tmp_path, caplog):
    server = tmp_path / "hung_server.py"
    server.write_text(
        "import sys, time\nsys.stdin.readline()\ntime.sleep(60)\n",
        encoding="utf-8",
    )

    async def run():
        command = subprocess.list2cmdline([sys.executable, "-u", str(server)])
        connection = MCPServerConnection("closed-startup", command, startup_timeout=5)
        assert await connection.connect()
        initializing = asyncio.create_task(connection.initialize())
        await asyncio.sleep(0)
        await connection.close()
        assert await initializing is False

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert "process exited" not in caplog.text
    assert "diagnostic bytes" not in caplog.text


def test_startup_failure_survives_close_cancelling_stderr_drain(tmp_path, monkeypatch):
    server = tmp_path / "failed_startup.py"
    server.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
    drain_started = asyncio.Event()

    async def blocked_drain(_stream):
        drain_started.set()
        await asyncio.Event().wait()

    async def interrupted_request(_request, *, timeout):
        assert timeout == 5
        assert connection.process is not None
        await connection.process.wait()
        raise MCPRequestInterruptedError("server exited during startup")

    async def run():
        nonlocal connection
        connection = MCPServerConnection(
            "failed-startup",
            subprocess.list2cmdline([sys.executable, "-u", str(server)]),
            startup_timeout=5,
        )
        monkeypatch.setattr(connection, "_drain_stderr", blocked_drain)
        monkeypatch.setattr(connection, "_send_request", interrupted_request)
        assert await connection.connect()
        await drain_started.wait()
        initializing = asyncio.create_task(connection.initialize())
        await connection.process.wait()
        await asyncio.sleep(0)
        closing = asyncio.create_task(connection.close())
        try:
            assert await initializing is False
            await closing
        finally:
            await asyncio.gather(initializing, closing, return_exceptions=True)

    connection = None
    asyncio.run(run())


@pytest.mark.parametrize("cancel", [False, True])
def test_noisy_timeout_and_cancellation_clean_up_and_reconnect(tmp_path, cancel):
    server = tmp_path / "hanging_server.py"
    server.write_text(
        "import sys, time\n"
        "import json\n"
        "sys.stderr.buffer.write(b'x' * 1048576)\n"
        "sys.stderr.buffer.flush()\n"
        "request = json.loads(sys.stdin.readline())\n"
        "if request['method'] == 'initialize':\n"
        "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {}}), flush=True)\n"
        "else:\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )

    async def run():
        command = subprocess.list2cmdline([sys.executable, "-u", str(server)])
        connection = MCPServerConnection("hanging", command, request_timeout=2)
        assert await connection.connect()
        process = connection.process
        request_written = asyncio.Event()
        assert process is not None and process.stdin is not None
        drain = process.stdin.drain

        async def drain_and_signal():
            await drain()
            request_written.set()

        process.stdin.drain = drain_and_signal
        try:
            request = asyncio.create_task(
                connection._send_request({"id": "1", "method": "test"}, timeout=2)
            )
            if cancel:
                await request_written.wait()
                request.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await request
            else:
                with pytest.raises(MCPRequestTimeoutError):
                    await request
            assert process is not None and process.returncode is not None
            assert await connection.connect()
            assert await connection.initialize()
        finally:
            await connection.close()
        assert connection.process is None

    asyncio.run(run())
