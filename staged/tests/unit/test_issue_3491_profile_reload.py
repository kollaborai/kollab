"""Reloading one profile preserves the rest of the running session."""

import json

import pytest

from kollabor.state.local import LocalStateService
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


@pytest.mark.asyncio
@pytest.mark.parametrize("name,reload_profile", [("work", True), ("new", False), ("openai-oauth", False)])
async def test_activation_refreshes_only_the_target(tmp_path, monkeypatch, name, reload_profile):
    home = tmp_path / "home"
    config = home / ".kollab" / "config.json"
    config.parent.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    data = {"kollabor": {"llm": {"profiles": {
        "work": {"provider": "openai", "model": "old"},
    }}}}
    config.write_text(json.dumps(data), encoding="utf-8")
    manager = ProfileManager(config={}, local_folder=tmp_path / "workspace")
    manager.get_profile("default").model = "session-model"
    manager.add_profile(LLMProfile(name="session-only", provider="openai", model="private"))
    data["kollabor"]["llm"]["profiles"][name] = {"provider": "openai", "model": "updated"}
    config.write_text(json.dumps(data), encoding="utf-8")

    state = LocalStateService(None, manager)
    await state.set_active_profile(name, reload_profile=reload_profile)
    await state.set_active_profile(name, reload_profile=reload_profile)

    assert manager.get_profile(name).model == "updated"
    assert manager.get_profile("default").model == "session-model"
    assert manager.get_profile("session-only").model == "private"
