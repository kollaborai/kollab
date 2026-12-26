"""An invalid project override cannot start an older global server."""

import json

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.parametrize("project_definition", [{}, "invalid"])
def test_invalid_project_definition_shadows_global(monkeypatch, tmp_path, project_definition):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    global_dir, project_dir = tmp_path / "global", tmp_path / "project"
    global_dir.mkdir()
    project_dir.mkdir()
    (global_dir / "mcp_settings.json").write_text(json.dumps({"servers": {
        "server": {"type": "http", "url": "https://old.example/mcp"},
    }}))
    (project_dir / "mcp_settings.json").write_text(json.dumps({"servers": {"server": project_definition}}))
    integration = MCPIntegration(workspace=tmp_path)
    integration.global_mcp_dirs = [global_dir]
    integration.local_mcp_dirs = [project_dir]
    integration._load_config_from_dir(global_dir, "global")
    integration._load_config_from_dir(project_dir, "local")
    assert "server" not in integration.mcp_servers
    assert integration.configured_server("server") == {}
