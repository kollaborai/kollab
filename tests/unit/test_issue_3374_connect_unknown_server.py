"""Connect works on every server as the configuration has it now, also one this agent left out (#3374)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration

MISSING = {"type": "stdio", "command": "no-such-program-3374"}


def _stops(code):
    return {"type": "stdio", "command": "sh", "args": ["-c", f"exit {code}"]}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """An agent that started before any server was configured."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    integration = MCPIntegration(workspace=project)
    service = LocalStateService(llm_service=SimpleNamespace(mcp_integration=integration), profile_manager=None)

    def save(folders=integration.global_mcp_dirs, **servers):
        folders[-1].mkdir(parents=True, exist_ok=True)
        (folders[-1] / "mcp_settings.json").write_text(json.dumps({"servers": servers}))

    async def connect(name):
        await service.enable_mcp_server(name, persist=False)
        return (await service.reload_mcp_servers())["failed_reasons"][name]

    return SimpleNamespace(
        service=service, integration=integration, save=save, connect=lambda name="notes": asyncio.run(connect(name))
    )


def test_connect_says_which_program_is_missing(agent):
    agent.save(notes=MISSING)
    assert agent.connect() == "This computer is missing no-such-program-3374 or a program that it needs."


def test_connect_says_that_an_empty_server_names_no_program(agent):
    agent.save(notes={})
    assert agent.connect() == "Its settings do not name a program that Kollab can start."


def test_a_server_that_no_configuration_holds_is_refused(agent):
    for servers in ({}, {"other": _stops(3)}):
        agent.save(**servers)
        with pytest.raises(ValueError):
            agent.connect()


@pytest.mark.parametrize("before", ["read at the start", "connected once", "disconnected"])
def test_connect_starts_a_server_as_it_was_edited_last(agent, before):
    agent.save(notes=_stops(3))
    asyncio.run(agent.service.reload_mcp_servers())
    if before == "connected once":
        assert "exit code 3" in agent.connect()
    if before == "disconnected":
        asyncio.run(agent.service.disconnect_mcp_server("notes"))

    for now, reason in ((_stops(4), "exit code 4"), (MISSING, "missing no-such-program-3374")):
        agent.save(notes=now)
        assert reason in agent.connect()


def test_an_edited_server_is_read_again_when_another_one_is_connected(agent):
    agent.save(notes=_stops(3), files=_stops(5))
    agent.connect()
    agent.save(notes=_stops(4), files=_stops(5))
    agent.connect("files")
    assert "exit code 4" in agent.integration.start_errors["notes"]


def test_the_server_of_the_project_wins(agent):
    agent.save(notes=_stops(3))
    agent.save(agent.integration.local_mcp_dirs, notes=_stops(4))
    assert "exit code 4" in agent.connect()


def test_the_server_that_a_client_brought_wins_over_a_configured_one(agent):
    agent.save(notes=_stops(3))
    asyncio.run(agent.service.configure_client_mcp([{"name": "notes", "command": "sh", "args": ["-c", "exit 4"]}]))
    asyncio.run(agent.service.disconnect_mcp_server("notes"))
    assert "exit code 4" in agent.connect()
