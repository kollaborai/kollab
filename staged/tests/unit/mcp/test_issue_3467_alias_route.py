"""Identity conflicts remain visible across the session state boundary."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_identity_conflict_is_returned_to_the_session_ui(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.session_servers['fixture'] = {'type': 'http', 'enabled': True}
    integration.server_errors['fixture'] = 'tool_identity_collision'
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    session = SimpleNamespace(state=state)
    monkeypatch.setattr(sessions, 'get_session_registry', lambda: SimpleNamespace(get=lambda _id: session))
    response = await sessions.get_session_mcp('fixture-session')
    assert response['servers']['fixture']['status'] == 'disconnected'
    assert response['servers']['fixture']['error_code'] == 'tool_identity_collision'
