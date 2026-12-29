import asyncio
import json
import threading
import time

import pytest
from kollabor_engine.routes import mcp


@pytest.mark.asyncio
async def test_concurrent_adds_preserve_both_servers(tmp_path, monkeypatch):
    config = tmp_path / "mcp.json"
    config.write_text('{"servers": {}}')
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", config)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    original_save = mcp._save_mcp_config

    def delayed_save(value):
        time.sleep(0.05)
        original_save(value)

    monkeypatch.setattr(mcp, "_save_mcp_config", delayed_save)
    await asyncio.gather(
        *(
            mcp.add_server(mcp.AddServerRequest(name=name, command="python -V"))
            for name in ("one", "two")
        )
    )

    assert set(json.loads(config.read_text())["servers"]) == {"one", "two"}


@pytest.mark.parametrize("operation", ["add", "remove", "update"])
@pytest.mark.parametrize("io_method", ["load", "save"])
async def test_mutations_do_not_block_event_loop_during_config_io(
    operation, io_method, tmp_path, monkeypatch
):
    config = tmp_path / "mcp.json"
    config.write_text(
        json.dumps(
            {"servers": {"existing": {"type": "stdio", "command": "python -V"}}}
        )
    )
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", config)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)

    original_io = getattr(mcp, f"_{io_method}_mcp_config")
    loop = asyncio.get_running_loop()
    io_active = threading.Event()
    canary_release = threading.Event()
    canary_ran = asyncio.Event()
    observed = []

    def record_canary():
        observed.append(io_active.is_set())
        canary_ran.set()
        canary_release.set()

    def delayed_io(*args, **kwargs):
        io_active.set()
        loop.call_soon_threadsafe(record_canary)
        canary_release.wait(timeout=5)
        io_active.clear()
        return original_io(*args, **kwargs)

    monkeypatch.setattr(mcp, f"_{io_method}_mcp_config", delayed_io)

    if operation == "add":
        await mcp.add_server(mcp.AddServerRequest(name="new", command="python -V"))
    elif operation == "remove":
        await mcp.remove_server("existing")
    else:
        await mcp.update_server(
            "existing", mcp.UpdateServerRequest(command="python -V")
        )

    await canary_ran.wait()
    assert observed == [True]
