"""In-place changes to a session setting must invalidate attach ownership."""

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


class NestedMutationNotObserved(AssertionError):
    """A later in-place change was invisible to the attach observer."""


@pytest.mark.xfail(strict=True, raises=NestedMutationNotObserved, reason="Nested mutations are not yet tracked")
@pytest.mark.parametrize("field", ["enabled", "environment", "arguments"])
def test_in_place_changes_invalidate_the_server_watch(monkeypatch, tmp_path, field):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.session_servers["server"] = {
        "enabled": True, "env": {"EXAMPLE": "one"}, "args": ["one"],
    }
    operation = integration._mcp_mutations.begin(["server"], lifetime=30)
    setting = integration.session_servers["server"]
    if field == "enabled":
        setting["enabled"] = False
    elif field == "environment":
        setting["env"]["EXAMPLE"] = "two"
    else:
        setting["args"].append("two")
    if not integration._mcp_mutations.changed(operation, "server"):
        raise NestedMutationNotObserved(field)
