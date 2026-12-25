"""Startup and running-agent attach deadlines (#3216)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from kollabor_engine import daemon_pool


@pytest.fixture
def setup_pool(monkeypatch, tmp_path):
    pool = daemon_pool.DaemonPool()
    monkeypatch.setattr(pool, "_assign_identity", lambda *args: "agent")
    monkeypatch.setattr(pool, "_await_socket", AsyncMock(return_value="agent.sock"))
    monkeypatch.setattr(pool, "_reap_launcher", AsyncMock())
    monkeypatch.setattr("kollabor_config.proc_ctl.start_child", Mock(return_value=object()))
    return pool, tmp_path


def setup_transport(monkeypatch):
    reader = SimpleNamespace(readline=AsyncMock(return_value=b'{"type":"attach_ack"}\n'))
    writer = SimpleNamespace(write=Mock(), drain=AsyncMock(), close=Mock(), wait_closed=AsyncMock())
    monkeypatch.setattr(
        "kollabor_rpc.open_unix_connection_with_large_buffer",
        AsyncMock(return_value=(reader, writer)),
    )
    monkeypatch.setattr(daemon_pool.DaemonHandle, "_read_loop", AsyncMock())
    return writer


@pytest.mark.asyncio
async def test_slow_first_answer_gets_remaining_start_budget(setup_pool, monkeypatch):
    pool, workspace = setup_pool
    setup_transport(monkeypatch)
    waits = []

    async def simulated_wait(awaitable, timeout):
        waits.append(timeout)
        if timeout <= 11:
            awaitable.close()
            raise TimeoutError()
        return await awaitable

    monkeypatch.setattr(asyncio, "wait_for", simulated_wait)
    handle = await pool.spawn("slow", workspace=str(workspace))
    assert handle is pool.get("slow")
    assert all(11 < timeout <= daemon_pool.SPAWN_TIMEOUT_SECONDS for timeout in waits)
    await handle.close(stop_process=False)


@pytest.mark.asyncio
async def test_unanswered_start_stops_agent_and_explains_timeout(setup_pool, monkeypatch):
    pool, workspace = setup_pool
    writer = setup_transport(monkeypatch)
    close = AsyncMock()
    monkeypatch.setattr(daemon_pool.DaemonHandle, "close", close)

    async def no_answer(awaitable, timeout):
        if getattr(awaitable, "cr_code", None) and awaitable.cr_code.co_name == "connect":
            return await awaitable
        awaitable.close()
        raise TimeoutError()

    monkeypatch.setattr(asyncio, "wait_for", no_answer)
    with pytest.raises(TimeoutError, match="did not answer"):
        await pool.spawn("silent", workspace=str(workspace))
    close.assert_awaited_once()
    writer.close.assert_called_once()
    assert pool.get("silent") is None


@pytest.mark.asyncio
async def test_running_agent_attach_retains_ten_second_timeout(monkeypatch):
    writer = setup_transport(monkeypatch)
    waits = []

    async def no_answer(awaitable, timeout):
        waits.append(timeout)
        awaitable.close()
        raise TimeoutError()

    monkeypatch.setattr(asyncio, "wait_for", no_answer)
    handle = daemon_pool.DaemonHandle("existing", "agent", None)
    with pytest.raises(TimeoutError):
        await handle.connect("agent.sock")
    assert waits == [10.0]
    writer.close.assert_called_once()
