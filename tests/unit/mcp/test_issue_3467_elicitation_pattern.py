"""Older standard forms can validate patterns without unbounded matching."""

import asyncio

import pytest
from mcp import types

from kollabor_agent import mcp_elicitation
from kollabor_agent.mcp_elicitation import MCPElicitationBroker


@pytest.mark.asyncio
async def test_pattern_rejects_mismatch_then_accepts_matching_answer():
    broker = MCPElicitationBroker()
    owner = object()
    params = types.ElicitRequestFormParams(message="Name", requestedSchema={"type": "object", "properties": {
        "name": {"type": "string", "pattern": "^[A-Za-z]+$"}}, "required": ["name"]})
    task = asyncio.create_task(broker.request("docs", owner, params))
    try:
        waiter = asyncio.create_task(broker.changed.wait())
        completed, _ = await asyncio.wait({task, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert waiter in completed and not task.done()
        request = broker.list_pending(owner)[0]
        with pytest.raises(ValueError):
            broker.respond(owner, request["id"], "accept", {"name": "123"})
        assert broker.respond(owner, request["id"], "accept", {"name": "Ada"})
        assert (await asyncio.wait_for(task, 30)).content == {"name": "Ada"}
    finally:
        task.cancel()
        waiter.cancel()
        await asyncio.gather(task, waiter, return_exceptions=True)


def test_pattern_timeout_rejects_the_value(monkeypatch):
    class Expired:
        def test(self, *_args):
            raise mcp_elicitation.ecma.MatchLimitError("limit")

    monkeypatch.setattr(mcp_elicitation, "_compile_pattern", lambda _pattern: Expired())
    errors = list(mcp_elicitation._bounded_pattern(None, "(a+)+$", "a" * 1000 + "!", {}))
    assert len(errors) == 1
