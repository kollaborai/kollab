"""MCP interaction requests are scoped, validated, and cancellable."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_form_response_is_owned_validated_and_one_shot():
    broker = MCPElicitationBroker()
    owner, other = object(), object()
    params = types.ElicitRequestFormParams(message="Choose an option", requestedSchema={
        "type": "object", "properties": {"name": {"type": "string", "minLength": 2},
                                          "choice": {"type": "string", "enum": ["a", "b"]}},
        "required": ["name", "choice"],
    })
    task = asyncio.create_task(broker.request("docs", owner, params))
    await asyncio.wait_for(broker.changed.wait(), 30)
    request = broker.list_pending(owner)[0]
    assert request["server"] == "docs"
    assert broker.list_pending(other) == []
    assert not broker.respond(other, request["id"], "accept", {"name": "Ada", "choice": "a"})
    with pytest.raises(ValueError):
        broker.respond(owner, request["id"], "accept", {"name": "A", "choice": "z"})
    assert broker.respond(owner, request["id"], "accept", {"name": "Ada", "choice": "a"})
    assert not broker.respond(owner, request["id"], "accept", {"name": "Ada", "choice": "a"})
    result = await asyncio.wait_for(task, 30)
    assert result.action == "accept"
    assert result.content == {"name": "Ada", "choice": "a"}
    assert broker.list_pending(owner) == []


@pytest.mark.asyncio
async def test_disconnect_cancels_only_matching_connection():
    broker = MCPElicitationBroker()
    first, second = object(), object()
    params = types.ElicitRequestFormParams(message="Confirm", requestedSchema={"type": "object", "properties": {}})
    one = asyncio.create_task(broker.request("one", first, params))
    two = asyncio.create_task(broker.request("two", second, params))
    await asyncio.wait_for(broker.changed.wait(), 30)
    broker.changed.clear()
    if not broker.list_pending(second):
        await asyncio.wait_for(broker.changed.wait(), 30)
    await broker.cancel_owner(first)
    assert (await asyncio.wait_for(one, 30)).action == "cancel"
    pending = broker.list_pending(second)
    assert len(pending) == 1
    assert broker.respond(second, pending[0]["id"], "decline", None)
    assert (await asyncio.wait_for(two, 30)).action == "decline"


@pytest.mark.asyncio
async def test_url_mode_requires_safe_external_url():
    broker = MCPElicitationBroker()
    owner = object()
    for url in ("javascript:alert(1)", "https://user:secret@example.com/", "http://example.com/"):
        params = types.ElicitRequestURLParams(mode="url", message="Continue", url=url)
        with pytest.raises(ValueError):
            await broker.request("one", owner, params)
    assert broker.list_pending(owner) == []
