"""An older stdio server can report an update after resource subscription."""

import asyncio
import shlex
import sys

import pytest

from kollabor_agent.mcp_stdio_client import MCPServerConnection


@pytest.mark.asyncio
async def test_legacy_stdio_resource_update(tmp_path):
    fixture = tmp_path / "server.py"
    fixture.write_text('''import json, sys
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "notifications/initialized":
        continue
    if method == "server/discover":
        result = {"error": {"code": -32601, "message": "not found"}}
    elif method == "initialize":
        result = {"result": {"protocolVersion": "2025-11-25", "capabilities": {"resources": {"subscribe": True}},
                             "serverInfo": {"name": "fixture", "version": "1"}}}
    elif method == "resources/subscribe":
        result = {"result": {}}
    elif method == "resources/read":
        result = {"result": {"contents": [{"uri": "docs://guide", "text": "hello"}]}}
    else:
        result = {"error": {"code": -32601, "message": "not found"}}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], **result}), flush=True)
    if method == "resources/subscribe":
        print(json.dumps({"jsonrpc": "2.0", "method": "notifications/resources/updated",
                          "params": {"uri": "docs://guide"}}), flush=True)
''')
    connection = MCPServerConnection("fixture", shlex.join([sys.executable, str(fixture)]))
    delivered = asyncio.Event()
    try:
        assert await connection.connect()
        assert await connection.initialize()
        assert connection.protocol_version == "2025-11-25"
        invalidate = connection._invalidate_content

        def observe_invalidation():
            invalidate()
            delivered.set()

        connection._invalidate_content = observe_invalidation
        before = connection.content_revision
        assert (await connection.read_resource("docs://guide"))["contents"][0]["text"] == "hello"
        await asyncio.wait_for(delivered.wait(), 30)
        assert connection.content_revision != before
        assert connection.resource_notifications_available is True
    finally:
        await connection.close()
