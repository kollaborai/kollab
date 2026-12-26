"""Session setting containers report later in-place changes."""

import pytest

from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedSettings


@pytest.mark.parametrize("action", [
    lambda value: value["env"].update({"A": "two"}),
    lambda value: value["env"].setdefault("B", "two"),
    lambda value: value["env"].pop("A"),
    lambda value: value["env"].clear(),
    lambda value: value["args"].append("c"),
    lambda value: value["args"].extend(["c"]),
    lambda value: value["args"].insert(0, "c"),
    lambda value: value["args"].pop(),
    lambda value: value["args"].remove("a"),
    lambda value: value["args"].reverse(),
    lambda value: value["args"].sort(),
    lambda value: value["args"].clear(),
    lambda value: value["args"].__setitem__(slice(0, 1), ["c"]),
    lambda value: value["args"].__delitem__(0),
])
def test_nested_dictionary_and_list_methods_invalidate_a_watch(action):
    tracker = MCPMutationTracker()
    settings = MCPTrackedSettings(tracker.mark)
    settings["server"] = {"env": {"A": "one"}, "args": ["a", "b"]}
    operation = tracker.begin(["server"], lifetime=30)
    action(settings["server"])
    assert tracker.changed(operation, "server")


def test_replaced_top_level_setting_does_not_own_old_references():
    tracker = MCPMutationTracker()
    settings = MCPTrackedSettings(tracker.mark)
    settings["server"] = {"env": {"A": "one"}}
    old = settings["server"]
    settings["server"] = {"env": {"A": "two"}}
    operation = tracker.begin(["server"], lifetime=30)
    old["env"]["A"] = "late"
    assert not tracker.changed(operation, "server")
    assert settings["server"]["env"]["A"] == "two"


def test_nested_write_by_the_current_owner_is_not_a_conflict():
    tracker = MCPMutationTracker()
    settings = MCPTrackedSettings(tracker.mark)
    settings["server"] = {"env": {"A": "one"}}
    operation = tracker.begin(["server"], lifetime=30)
    with tracker.own(operation, "server"):
        settings["server"]["env"]["A"] = "two"
    assert not tracker.changed(operation, "server")
