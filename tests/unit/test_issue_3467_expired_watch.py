"""Expired attach watches retain conflict evidence until cleanup is confirmed."""

import pytest

from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict


@pytest.mark.xfail(strict=True, raises=TypeError, reason="Expired cleanup records are not implemented")
def test_expired_watch_is_unusable_for_attach_but_available_for_cleanup():
    clock = [0.0]
    tracker = MCPMutationTracker(now=lambda: clock[0], limit=1)
    values = MCPTrackedDict(tracker.mark)
    record = {"fixture": "record"}
    operation = tracker.begin(["server"], lifetime=1, data=record, preserve_expired=True)
    clock[0] = 1.0

    with pytest.raises(ValueError, match="no longer"):
        tracker.data(operation)
    with pytest.raises(ValueError, match="no longer"):
        with tracker.own(operation, "server"):
            pytest.fail("An expired operation was allowed to start work")
    with pytest.raises(ValueError, match="Too many"):
        tracker.begin(["other"], lifetime=1)

    assert tracker.expired_operations() == [operation]
    assert tracker.expired_data(operation) is record
    with tracker.own_expired(operation, "server"):
        values["server"] = "cleanup"
    assert not tracker.changed_expired(operation, "server")
    values["server"] = "later direct action"
    assert tracker.changed_expired(operation, "server")
    tracker.finish_expired(operation)
    assert tracker.expired_operations() == []
    assert tracker.begin(["other"], lifetime=1)
