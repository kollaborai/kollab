"""Invalid saved values must not take down unrelated settings."""

import json

import pytest
from kollabor_engine.routes import mcp

from kollabor_ai.profile_manager import ProfileManager


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    home = tmp_path / "home"
    path = home / ".kollab" / "config.json"
    path.parent.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return path


def write_profiles(path, **llm):
    path.write_text(json.dumps({"kollabor": {"llm": llm}}), encoding="utf-8")


def test_bad_timeout_does_not_break_profile_list(config_file, tmp_path, caplog):
    write_profiles(config_file, profiles={
        "bad": {"provider": "openai", "timeout": "30"},
        "good": {"provider": "openai", "timeout": 42},
    })
    manager = ProfileManager(config={}, local_folder=tmp_path / "workspace")
    profiles = {p.name: p.to_dict() for p in manager.list_profiles()}
    assert profiles["bad"]["timeout"] == 0
    assert profiles["good"]["timeout"] == 42
    assert "bad" in caplog.text and "timeout" in caplog.text
    assert json.loads(config_file.read_text())["kollabor"]["llm"]["profiles"]["bad"]["timeout"] == "30"


@pytest.mark.parametrize("active", [["work"], {"name": "work"}])
def test_bad_active_profile_does_not_prevent_start(config_file, tmp_path, caplog, active):
    write_profiles(config_file, active_profile=active, profiles={
        "work": {"provider": "openai", "model": "model"},
    })
    manager = ProfileManager(config={}, local_folder=tmp_path / "workspace")
    assert manager.get_profile("work") is not None
    assert "active_profile" in caplog.text
    assert json.loads(config_file.read_text())["kollabor"]["llm"]["active_profile"] == active


@pytest.mark.asyncio
async def test_bad_server_is_hidden_but_preserved_on_save(tmp_path, monkeypatch, caplog):
    path = tmp_path / "mcp_settings.json"
    path.write_text(json.dumps({"servers": {"bad": "text", "good": {"command": "good"}}}))
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    listing = await mcp.list_servers()
    assert listing["servers"] == {"good": {"command": "good"}}
    assert listing["total"] == 1
    assert "bad" in caplog.text
    await mcp.add_server(mcp.AddServerRequest(name="other", command="other"))
    assert json.loads(path.read_text())["servers"]["bad"] == "text"
