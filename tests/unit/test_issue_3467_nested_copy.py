"""Snapshots of tracked MCP settings must not retain live observers."""

import copy

from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedSettings


def test_deep_copy_of_settings_is_an_independent_snapshot():
    tracker = MCPMutationTracker()
    settings = MCPTrackedSettings(tracker.mark)
    settings["server"] = {"env": {"A": "one"}, "args": ["a"]}
    operation = tracker.begin(["server"], lifetime=30)
    snapshot = copy.deepcopy(settings)
    snapshot["server"]["env"]["A"] = "two"
    snapshot["server"]["args"].append("b")
    assert settings["server"]["env"]["A"] == "one"
    assert not tracker.changed(operation, "server")


def test_deep_copy_of_an_entry_does_not_notify_the_original():
    tracker = MCPMutationTracker()
    settings = MCPTrackedSettings(tracker.mark)
    settings["server"] = {"env": {"A": "one"}}
    operation = tracker.begin(["server"], lifetime=30)
    snapshot = copy.deepcopy(settings["server"])
    snapshot["env"]["A"] = "two"
    assert settings["server"]["env"]["A"] == "one"
    assert not tracker.changed(operation, "server")
