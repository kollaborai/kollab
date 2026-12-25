"""Content from a replaced connection must not reach the new session."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_resource_result_is_rejected_after_connection_replacement():
    started, finish = asyncio.Event(), asyncio.Event()

    class Connection:
        initialized = True
        capabilities = ["resources"]
        content_revision = "old:1"
        resource_notifications_available = True

        async def read_resource(self, _uri):
            started.set()
            await finish.wait()
            return {"contents": [{"uri": "docs://guide", "text": "old server data"}]}

    connection = Connection()
    integration = SimpleNamespace(server_connections={"one": connection})
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    task = asyncio.create_task(state.access_mcp_primitive("one", "read_resource", {"uri": "docs://guide"}))
    await asyncio.wait_for(started.wait(), 30)
    integration.server_connections["one"] = Connection()
    finish.set()
    with pytest.raises(ValueError):
        await asyncio.wait_for(task, 30)
