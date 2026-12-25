"""All MCP content operations reject results from a replaced connection."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
@pytest.mark.parametrize("action,inputs,capability", [
    ("list_resources", {}, "resources"),
    ("list_resource_templates", {}, "resources"),
    ("list_prompts", {}, "prompts"),
    ("get_prompt", {"name": "guide", "arguments": {}}, "prompts"),
])
async def test_replaced_connection_discards_all_primitive_results(action, inputs, capability):
    started, finish = asyncio.Event(), asyncio.Event()

    async def operation(*_args):
        started.set()
        await finish.wait()
        return []

    connection = SimpleNamespace(initialized=True, capabilities=[capability], **{action: operation})
    integration = SimpleNamespace(server_connections={"one": connection})
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    task = asyncio.create_task(state.access_mcp_primitive("one", action, inputs))
    await asyncio.wait_for(started.wait(), 30)
    integration.server_connections["one"] = SimpleNamespace(initialized=True)
    finish.set()
    with pytest.raises(ValueError):
        await asyncio.wait_for(task, 30)
