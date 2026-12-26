"""Expired cleanup must wait for the in-flight owner and retain conflicts."""

import asyncio

import pytest

from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict


def test_active_owner_blocks_expired_cleanup_and_retirement():
    clock = [0.0]
    tracker = MCPMutationTracker(now=lambda: clock[0])
    operation = tracker.begin(["server"], lifetime=1, data="record", preserve_expired=True)
    with tracker.own(operation, "server"):
        clock[0] = 1.0
        assert tracker.expired_data(operation) == "record"
        with pytest.raises(ValueError, match="cannot own"):
            with tracker.own_expired(operation, "server"):
                pytest.fail("Cleanup overlapped an active owner")
        with pytest.raises(ValueError, match="still active"):
            tracker.finish_expired(operation)
    with tracker.own_expired(operation, "server"):
        pass
    tracker.finish_expired(operation)


@pytest.mark.asyncio
async def test_direct_change_after_expiry_is_retained_as_conflict():
    clock = [0.0]
    tracker = MCPMutationTracker(now=lambda: clock[0])
    values = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=1, preserve_expired=True)
    with tracker.own(operation, "server"):
        clock[0] = 1.0

        async def direct_change():
            values["server"] = "later"

        await asyncio.create_task(direct_change())
    assert tracker.changed_expired(operation, "server")
    with pytest.raises(ValueError, match="cannot own"):
        with tracker.own_expired(operation, "server"):
            pytest.fail("Cleanup took ownership after a later change")
    assert values["server"] == "later"
