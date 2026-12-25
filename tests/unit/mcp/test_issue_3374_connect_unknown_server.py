"""Connect works on every server of the configuration, also one this agent left out (#3374)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent import MCPManager
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """An agent that read the configuration before the server could be started."""
    settings = tmp_path / "mcp_settings.json"
    monkeypatch.setattr(MCPManager, "__init__", lambda self: setattr(self, "config_path", settings))
    integration = MCPIntegration()
    integration.mcp_servers = {}
    monkeypatch.setattr(integration, "_load_mcp_config", lambda: None)
    service = LocalStateService(llm_service=SimpleNamespace(mcp_integration=integration), profile_manager=None)
    return service, settings


def test_connect_says_which_program_is_missing(agent):
    service, settings = agent
    settings.write_text(json.dumps({"servers": {"notes": {"type": "stdio", "command": "no-such-program-3374"}}}))

    async def connect():
        await service.enable_mcp_server("notes", persist=False)
        return await service.reload_mcp_servers()

    assert asyncio.run(connect())["failed_reasons"] == {
        "notes": "This computer is missing no-such-program-3374 or a program that it needs."
    }


def test_a_server_that_no_configuration_holds_is_refused(agent):
    service, settings = agent
    for text in (None, "{}", json.dumps({"servers": {"other": {"type": "stdio", "command": "sh"}}})):
        if text is not None:
            settings.write_text(text)
        with pytest.raises(ValueError):
            asyncio.run(service.enable_mcp_server("notes", persist=False))
