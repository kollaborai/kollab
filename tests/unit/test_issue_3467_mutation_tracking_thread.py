"""A copied context must not grant an attach's ownership to another thread."""

import asyncio

import pytest

from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict


@pytest.mark.asyncio
async def test_worker_thread_is_not_an_owned_attach_writer():
    tracker = MCPMutationTracker()
    values = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=30)
    with tracker.own(operation, "server"):
        await asyncio.to_thread(values.__setitem__, "server", "worker")
    assert tracker.changed(operation, "server")


def test_expired_scope_cannot_claim_a_replacement_watch():
    clock = [0.0]
    tracker = MCPMutationTracker(now=lambda: clock[0])
    values = MCPTrackedDict(tracker.mark)
    old = tracker.begin(["server"], lifetime=1)
    with tracker.own(old, "server"):
        clock[0] = 1.0
        current = tracker.begin(["server"], lifetime=1)
        values["server"] = "late"
    assert tracker.changed(current, "server")
