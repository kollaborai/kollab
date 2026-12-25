"""Apps can add a hosted Streamable HTTP server without a bridge."""

import json

import pytest

from kollabor.apps import registry
from kollabor.apps.service import AppsService
from kollabor.panels.apps import _install_form
from kollabor_agent.mcp_manager import MCPManager
from kollabor_agent.mcp_url_secret import resolve_url_query
from kollabor_ai import profile_manager


def _hosted(url):
    return {
        "name": "com.example/docs",
        "description": "Documentation",
        "version": "1",
        "remotes": [{"type": "streamable-http", "url": url}],
    }


@pytest.mark.asyncio
async def test_registry_http_adds_directly_without_a_runner_and_masks_preview(tmp_path, monkeypatch):
    secrets = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: secrets.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", secrets.get)
    url = "https://example.com/mcp?source=fixture-query-secret"
    app = registry.to_app(_hosted(url), lambda _: False)
    assert app["mcp"]["type"] == "http"
    assert app["requires"] == []
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    service = AppsService(
        catalog={"apps": [], "recommended": [], "featured": []},
        mcp_manager=manager,
        home=tmp_path,
        workspace=tmp_path,
        which=lambda _: None,
    )
    row = service._registry_row(app, {}, {})
    assert row["state"] == "available"
    assert row["preview"] == "https://example.com/mcp?••••••••"
    form = _install_form(service, row, app)
    assert form["sections"][0]["fields"][0]["label"] == "Connects to"
    assert "fixture-query-secret" not in json.dumps(form)
    assert (await service._add_mcp(app, {}))["ok"]
    saved = json.loads(manager.config_path.read_text())["servers"][app["id"]]
    assert saved["type"] == "http" and resolve_url_query(saved)["url"] == url
    assert "fixture-query-secret" not in manager.config_path.read_text()
    assert "command" not in saved and "args" not in saved
    changed = registry.to_app(_hosted("https://example.com/mcp?source=different"), lambda _: False)
    assert registry.fingerprint(app) != registry.fingerprint(changed)


@pytest.mark.asyncio
async def test_registry_fills_declared_address_variables_without_local_command(tmp_path):
    server = _hosted("https://{tenant}.example.com/mcp")
    server["remotes"][0]["variables"] = {"tenant": {"isRequired": True}}
    app = registry.to_app(server, lambda _: False)
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    service = AppsService(catalog={"apps": []}, mcp_manager=manager, home=tmp_path, workspace=tmp_path)
    assert (await service._add_mcp(app, {"TENANT": "docs"}))["ok"]
    saved = json.loads(manager.config_path.read_text())["servers"][app["id"]]
    assert saved["url"] == "https://docs.example.com/mcp"
