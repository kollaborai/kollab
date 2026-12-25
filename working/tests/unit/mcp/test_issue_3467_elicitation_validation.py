"""Untrusted interaction schemas and URLs are validated before display."""

import asyncio

import pytest
from mcp import types

from kollabor_agent.mcp_elicitation import MCPElicitationBroker, _safe_url


@pytest.mark.parametrize("url", ["https://example.com/\nsecret", "https://example.com/\u202eevil"])
def test_url_controls_are_rejected(url):
    with pytest.raises(ValueError):
        _safe_url(url)


@pytest.mark.asyncio
async def test_malformed_property_type_is_rejected_cleanly():
    broker = MCPElicitationBroker()
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={
        "type": "object", "properties": {"value": {"type": []}},
    })
    with pytest.raises(ValueError):
        await broker.request("docs", object(), params)


@pytest.mark.asyncio
async def test_multi_select_titled_enum_and_decline():
    broker = MCPElicitationBroker()
    owner = object()
    params = types.ElicitRequestFormParams(message="Choose", requestedSchema={
        "type": "object", "properties": {"colors": {"type": "array", "minItems": 1,
            "items": {"anyOf": [{"const": "r", "title": "Red"}, {"const": "b", "title": "Blue"}]}}},
        "required": ["colors"],
    })
    task = asyncio.create_task(broker.request("docs", owner, params))
    await asyncio.wait_for(broker.changed.wait(), 30)
    request_id = broker.list_pending(owner)[0]["id"]
    with pytest.raises(ValueError):
        broker.respond(owner, request_id, "accept", {"colors": ["not-a-choice"]})
    assert broker.respond(owner, request_id, "accept", {"colors": ["r", "b"]})
    assert (await asyncio.wait_for(task, 30)).content == {"colors": ["r", "b"]}
