"""Older stdio peers can ask the selected session for a user decision."""

import asyncio
import os
import shlex
import subprocess
import sys

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["form", "url", "required"])
async def test_legacy_server_initiated_elicitation(monkeypatch, tmp_path, mode):
    script = tmp_path / "peer.py"
    script.write_text('''import json, sys
mode = sys.argv[1]
original = None
for line in sys.stdin:
    body = json.loads(line)
    method = body.get("method")
    if method == "server/discover":
        answer = {"error": {"code": -32601, "message": "Method not found"}}
    elif method == "initialize":
        answer = {"result": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                             "serverInfo": {"name": "fixture", "version": "1"}}}
    elif method == "tools/list":
        answer = {"result": {"tools": [{"name": "probe", "inputSchema": {"type": "object"}}]}}
    elif method == "tools/call":
        original = body["id"]
        if mode == "required":
            print(json.dumps({"jsonrpc": "2.0", "id": original, "error": {"code": -32042,
                "message": "Interaction required", "data": {"elicitations": [{"mode": "url", "message": "Continue",
                "url": "https://identity.example/authorize", "elicitationId": "flow"}]}}}), flush=True)
            continue
        params = ({"mode": "url", "message": "Continue", "url": "https://identity.example/authorize",
                   "elicitationId": "flow"} if mode == "url" else
                  {"mode": "form", "message": "Name", "requestedSchema": {"type": "object",
                   "properties": {"name": {"type": "string"}}}})
        print(json.dumps({"jsonrpc": "2.0", "id": "elicit", "method": "elicitation/create",
                          "params": params}), flush=True)
        continue
    elif body.get("id") == "elicit":
        result = body.get("result", {})
        answer = {"result": {"content": [{"type": "text", "text": result.get("action", "error")}]}}
        body["id"] = original
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": body["id"], **answer}), flush=True)
''')
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    args = [sys.executable, "-u", str(script), mode]
    command = subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
    integration.mcp_servers["fixture"] = {"type": "stdio", "command": command}
    call = waiter = None
    try:
        await integration.connect_mcp_server("fixture")
        connection = integration.server_connections["fixture"]
        assert connection.protocol_version == "2025-11-25"
        tool = next(iter(integration.tool_registry))
        call = asyncio.create_task(integration.call_mcp_tool(tool, {}, timeout=30))
        waiter = asyncio.create_task(integration.elicitation_broker.changed.wait())
        completed, _ = await asyncio.wait({call, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert waiter in completed and not call.done()
        request = integration.elicitation_broker.list_pending(connection)[0]
        assert request["mode"] == ("url" if mode == "required" else mode)
        content = {"name": "Ada"} if mode == "form" else None
        assert integration.elicitation_broker.respond(connection, request["id"], "accept", content)
        result = await asyncio.wait_for(call, 30)
        if mode == "required":
            assert "retry" in result["error"].lower()
        else:
            assert result["content"][0]["text"] == "accept"
    finally:
        for task in (call, waiter):
            if task is not None:
                task.cancel()
        await asyncio.gather(*(task for task in (call, waiter) if task is not None), return_exceptions=True)
        await integration.shutdown()
