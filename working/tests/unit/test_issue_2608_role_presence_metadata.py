"""Role metadata must survive the presence handoff to remote peers."""

import pytest

from kollabor_agent.runtime import AgentRuntime


def test_role_metadata_survives_presence_round_trip():
    local = AgentRuntime(name="claims-agent")
    local.display_name = "Claims Specialist"
    local.division = "Claims"

    record = local.to_presence_dict()
    remote = AgentRuntime.from_presence_dict(record)

    assert record.get("display_name") == "Claims Specialist"
    assert record.get("division") == "Claims"
    assert remote.display_name == "Claims Specialist"
    assert remote.division == "Claims"


@pytest.mark.asyncio
async def test_hub_startup_publishes_active_role_metadata(tmp_path, monkeypatch):
    import json

    from kollabor_agent import shell_executor
    from kollabor_agent.agent_manager import AgentManager
    from plugins.hub import plugin as hub_plugin_module
    from plugins.hub.plugin import HubPlugin

    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    role = project / ".kollab" / "agents" / "claims-agent"
    role.mkdir(parents=True)
    (role / "system_prompt.md").write_text("Claims", encoding="utf-8")
    (role / "agent.json").write_text(
        json.dumps({"display_name": "Claims Specialist", "division": "Claims"}),
        encoding="utf-8",
    )
    manager = AgentManager(project_path=project)
    resolved = manager.get_agent("claims-agent")
    assert resolved is not None
    manager._active_agent_name = resolved.name

    class EventBus:
        def get_service(self, name):
            assert name == "agent_manager"
            return manager

        def register_service(self, name, service):
            pass

    class Presence:
        def __init__(self, identity):
            self.identity = identity

        def publish(self):
            pass

        def startup_scan(self):
            pass

        @staticmethod
        def cleanup_stale_sockets():
            pass

    class DisplayTap:
        def __init__(self, **kwargs):
            pass

    class Empty:
        pass

    monkeypatch.setattr(hub_plugin_module, "PresenceManager", Presence)
    monkeypatch.setattr(shell_executor, "TOOL_SHELL_LISTENERS", [])
    monkeypatch.setattr(hub_plugin_module, "CoordinatorElection", Empty)
    monkeypatch.setattr(hub_plugin_module, "WorkQueue", Empty)
    monkeypatch.setattr(hub_plugin_module, "SweepScheduler", Empty)
    monkeypatch.setattr(hub_plugin_module, "DisplayTap", DisplayTap, raising=False)
    monkeypatch.setattr("plugins.hub.vault.archive_vaults", lambda **kwargs: None)

    plugin = HubPlugin()
    plugin._is_enabled = lambda: True
    plugin._active_model_details = lambda: ("", "", "", "")
    plugin._register_pipeline_tools = lambda: None
    await plugin._do_initialize(event_bus=EventBus(), config={"plugins.hub.project_scoped": True})

    remote = AgentRuntime.from_presence_dict(plugin._identity.to_presence_dict())
    assert (remote.display_name, remote.division) == ("Claims Specialist", "Claims")
