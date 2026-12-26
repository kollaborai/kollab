"""MCP attach watches distinguish operation writes from later changes."""

import asyncio
import math

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict


def test_same_value_and_reconnection_changes_are_visible():
    tracker = MCPMutationTracker()
    settings = MCPTrackedDict(tracker.mark)
    connections = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server", "other"], lifetime=30)
    with tracker.own(operation, "server"):
        settings["server"] = {"enabled": True}
        connections["server"] = object()
    assert not tracker.changed(operation, "server")
    settings["server"] = {"enabled": False}
    settings["server"] = {"enabled": True}
    assert tracker.changed(operation, "server")
    assert not tracker.changed(operation, "other")
    with pytest.raises(ValueError, match="changed"):
        with tracker.own(operation, "server"):
            pytest.fail("A changed server was reclaimed")


def test_overlapping_watches_do_not_claim_each_others_changes():
    tracker = MCPMutationTracker()
    values = MCPTrackedDict(tracker.mark)
    first = tracker.begin(["server"], lifetime=30)
    second = tracker.begin(["server"], lifetime=30)
    with tracker.own(first, "server"):
        values["server"] = 1
    assert not tracker.changed(first, "server")
    assert tracker.changed(second, "server")


@pytest.mark.asyncio
async def test_task_inheriting_a_finished_scope_is_a_foreign_writer():
    tracker = MCPMutationTracker()
    values = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=30)
    release = asyncio.Event()

    async def later():
        await release.wait()
        values["server"] = 1

    with tracker.own(operation, "server"):
        task = asyncio.create_task(later())
    release.set()
    await task
    assert tracker.changed(operation, "server")


@pytest.mark.asyncio
async def test_foreign_write_during_an_owned_step_remains_visible():
    tracker = MCPMutationTracker()
    values = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=30)
    release = asyncio.Event()
    done = asyncio.Event()

    async def other_task():
        await release.wait()
        values["server"] = "direct"
        done.set()

    task = asyncio.create_task(other_task())
    with tracker.own(operation, "server"):
        values["server"] = "attach-before"
        release.set()
        await done.wait()
        values["server"] = "attach-after"
    await task
    assert tracker.changed(operation, "server")


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Child tasks inherit the active owner scope")
@pytest.mark.asyncio
async def test_child_task_cannot_claim_its_parents_active_scope():
    tracker = MCPMutationTracker()
    values = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=30)

    async def child():
        values["server"] = "child"

    with tracker.own(operation, "server"):
        await asyncio.create_task(child())
    assert tracker.changed(operation, "server")


def test_mapping_mutation_methods_report_only_affected_names():
    seen = []
    values = MCPTrackedDict(seen.append)
    values.update({"a": 1, "b": 2})
    values.setdefault("a", 9)
    values.setdefault("c", 3)
    values |= {"d": 4}
    assert values.pop("missing", None) is None
    del values["a"]
    assert values.pop("b") == 2
    assert values.popitem() == ("d", 4)
    values.clear()
    assert seen == ["a", "b", "c", "d", "a", "b", "d", "c"]


def test_watches_expire_and_capacity_is_bounded():
    clock = [0.0]
    tracker = MCPMutationTracker(now=lambda: clock[0], limit=1)
    operation = tracker.begin(["server"], lifetime=1)
    with pytest.raises(ValueError, match="Too many"):
        tracker.begin(["other"], lifetime=1)
    clock[0] = 1.0
    with pytest.raises(ValueError, match="no longer"):
        tracker.changed(operation, "server")
    replacement = tracker.begin(["server"], lifetime=1)
    tracker.finish(replacement)
    with pytest.raises(ValueError, match="no longer"):
        tracker.finish(replacement)


@pytest.mark.parametrize("names,lifetime", [([], 1), ([[]], 1), (["a", "a"], 1), (["a"], math.inf)])
def test_invalid_watch_inputs_are_rejected(names, lifetime):
    with pytest.raises(ValueError, match="Invalid"):
        MCPMutationTracker().begin(names, lifetime=lifetime)


def test_live_agent_maps_report_mutations(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    operation = integration._mcp_mutations.begin(["server"], lifetime=30)
    with integration._mcp_mutations.own(operation, "server"):
        integration.session_servers["server"] = {"enabled": True}
    assert not integration._mcp_mutations.changed(operation, "server")
    integration.server_connections["server"] = object()
    assert integration._mcp_mutations.changed(operation, "server")
