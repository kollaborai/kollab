"""Failed MCP transports do not print user-supplied names or exceptions."""

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_stdio_client import MCPServerConnection


@pytest.mark.asyncio
async def test_failed_local_start_does_not_log_user_supplied_name(tmp_path, caplog):
    client = MCPServerConnection('private-local-marker', str(tmp_path / 'missing'))
    try:
        assert not await client.connect()
    finally:
        await client.close()
    assert 'private-local-marker' not in caplog.text


@pytest.mark.asyncio
async def test_failed_remote_start_does_not_log_user_supplied_name(caplog):
    def fail(_request):
        raise RuntimeError('private-exception-marker')

    client = MCPHttpConnection(
        'private-remote-marker', 'http://localhost/mcp', http_transport=httpx2.MockTransport(fail)
    )
    try:
        assert not await client.connect()
    finally:
        await client.close()
    assert 'private-remote-marker' not in caplog.text
    assert 'private-exception-marker' not in caplog.text
