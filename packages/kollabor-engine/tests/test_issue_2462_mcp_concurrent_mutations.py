import asyncio
import json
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
