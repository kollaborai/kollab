"""The /agent editor explains why non-project agents cannot be saved."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor.commands.system_commands.handlers.agent import AgentCommandHandler
from kollabor.commands.system_commands.handlers.agent_actions import (
    handle_agent_modal_actions,
)
from kollabor_agent.agent_manager import AgentManager
from kollabor_events.models import Event


@pytest.fixture
def machine(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    return home / ".kollab" / "agents"


def edit_modal(manager, name="coder"):
    handler = AgentCommandHandler(MagicMock(), MagicMock(), manager)
    return handler._get_edit_agent_modal_definition(name)


def assert_read_only_with_reason(modal):
    assert "form_action" not in modal
    assert [action["key"] for action in modal["actions"]] == ["Escape"]
    labels = [
        widget.get("value", "")
        for section in modal["sections"]
        for widget in section["widgets"]
    ]
    assert any("read-only in /agent" in value for value in labels)
    assert any("System Prompts" in value for value in labels)


def test_bundled_agent_edit_explains_read_only_and_does_not_offer_save(machine):
    assert_read_only_with_reason(edit_modal(AgentManager()))


def test_seeded_global_agent_edit_explains_read_only_and_does_not_offer_save(machine):
    folder = machine / "coder"
    folder.mkdir(parents=True)
    (folder / "system_prompt.md").write_text("seeded prompt")

    assert AgentManager().get_agent("coder").source == "global"
    assert_read_only_with_reason(edit_modal(AgentManager()))


def test_project_agent_edit_still_offers_save(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "project"
    local = project / ".kollab" / "agents" / "coder"
    local.mkdir(parents=True)
    home.mkdir()
    (local / "system_prompt.md").write_text("project prompt")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)

    modal = edit_modal(AgentManager())

    assert modal["form_action"] == "edit_agent_submit"
    assert any(action["key"] == "Ctrl+S" for action in modal["actions"])


def test_seeded_agent_submit_explains_refusal_without_trying_update():
    manager = MagicMock()
    manager.get_agent.return_value = SimpleNamespace(source="global")
    manager.update_agent.return_value = False
    handler = AgentCommandHandler(MagicMock(), MagicMock(), manager)
    data = {
        "command": {
            "action": "edit_agent_submit",
            "edit_agent_name": "coder",
            "form_data": {"name": "coder"},
        }
    }

    result = asyncio.run(
        handle_agent_modal_actions(
            data, Event(type="test", data={}, source="test"), handler
        )
    )

    message = result["display_messages"][0][1]
    assert "read-only in /agent" in message
    assert "System Prompts" in message
    assert "Failed to update agent" not in message
    manager.update_agent.assert_not_called()
