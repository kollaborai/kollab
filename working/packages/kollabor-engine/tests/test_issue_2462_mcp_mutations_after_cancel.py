import asyncio
import json
import threading

import pytest
from kollabor_engine.routes import mcp


@pytest.mark.asyncio
async def test_cancelled_mutation_keeps_lock_until_save_finishes(tmp_path, monkeypatch):
    config = tmp_path / "mcp.json"
    config.write_text('{"servers": {}}')
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", config)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    save = mcp._save_mcp_config
    first_started = threading.Event()
    release_first = threading.Event()
    second_started = threading.Event()

    def controlled_save(data):
        if data["servers"].get("first"):
            first_started.set()
            assert release_first.wait(10)
        else:
            second_started.set()
        save(data)

    monkeypatch.setattr(mcp, "_save_mcp_config", controlled_save)
    first = asyncio.create_task(
        mcp.add_server(mcp.AddServerRequest(name="first", command="python -V"))
    )
    assert await asyncio.to_thread(first_started.wait, 10)
    first.cancel()
    second = asyncio.create_task(
        mcp.add_server(mcp.AddServerRequest(name="second", command="python -V"))
    )

    second_started_while_first_save_running = await asyncio.to_thread(
        second_started.wait, 0.2
    )
    release_first.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    await second

    assert not second_started_while_first_save_running
    assert set(json.loads(config.read_text())["servers"]) == {"first", "second"}
