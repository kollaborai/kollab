"""Current stdio streams resource updates through subscriptions/listen."""

import asyncio
import os
import shlex
import subprocess
import sys

import pytest

from kollabor_agent.mcp_stdio_client import MCPServerConnection


@pytest.mark.asyncio
async def test_current_stdio_resource_update(tmp_path):
    fixture = tmp_path / "server.py"
    fixture.write_text('''import json, sys
subscription = None
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if "id" not in request:
        continue
    if method == "server/discover":
        result = {"supportedVersions": ["2026-07-28"], "capabilities": {"resources": {"subscribe": True}}}
    elif method == "subscriptions/listen":
        subscription = request["id"]
        meta = {"io.modelcontextprotocol/subscriptionId": subscription}
        ack = {"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
               "params": {"_meta": meta, "notifications": {"resourceSubscriptions": ["docs://guide"]}}}
        print(json.dumps(ack), flush=True)
        continue
    elif method == "resources/read":
        result = {"resultType": "complete", "contents": [{"uri": "docs://guide", "text": "hello"}]}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    if method == "resources/read" and subscription is not None:
        meta = {"io.modelcontextprotocol/subscriptionId": subscription}
        print(json.dumps({"jsonrpc": "2.0", "method": "notifications/resources/updated",
                          "params": {"_meta": meta, "uri": "docs://guide"}}), flush=True)
''')
    command = [sys.executable, str(fixture)]
    encoded = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
    connection = MCPServerConnection("fixture", encoded)
    delivered = asyncio.Event()
    try:
        assert await connection.connect()
        assert await connection.initialize()
        assert connection.protocol_version == "2026-07-28"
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
