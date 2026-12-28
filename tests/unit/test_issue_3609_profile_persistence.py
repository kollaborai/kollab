"""Session provider selection must not change the saved active provider."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService, ProfileActivationError
from kollabor_ai.profile_manager import ProfileManager


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    home = tmp_path / "home"
    config_dir = home / ".kollab"
    config_dir.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    path = config_dir / "config.json"
    path.write_text(json.dumps({"kollabor": {"llm": {
        "active_profile": "work",
        "profiles": {
            "work": {"provider": "openai", "model": "work-model"},
            "other": {"provider": "openai", "model": "other-model"},
        },
    }}}), encoding="utf-8")
    return ProfileManager(config={}, local_folder=tmp_path / "workspace"), path


def saved(path):
    return json.loads(path.read_text(encoding="utf-8"))["kollabor"]["llm"]["active_profile"]


@pytest.mark.asyncio
@pytest.mark.parametrize("persist", [False, True])
async def test_session_selection_and_restart(profiles, tmp_path, persist):
    manager, path = profiles
    state = LocalStateService(None, manager)
    await state.set_active_profile("other", persist=persist)
    assert manager.active_profile_name == "other"
    assert saved(path) == ("other" if persist else "work")
    restarted = ProfileManager(config={}, local_folder=tmp_path / "workspace")
    assert restarted.active_profile_name == ("other" if persist else "work")


@pytest.mark.asyncio
async def test_failed_switch_restores_session_without_saving_it(profiles):
    manager, path = profiles
    manager.set_active_profile("other", persist=False)
    reinitialize = AsyncMock(side_effect=[RuntimeError("failed"), True])
    state = LocalStateService(SimpleNamespace(api_service=SimpleNamespace(
        reinitialize_provider=reinitialize
    )), manager)
    with pytest.raises(ProfileActivationError):
        await state.set_active_profile("work")
    assert manager.active_profile_name == "other"
    assert saved(path) == "work"


@pytest.mark.asyncio
async def test_failed_persistent_switch_restores_saved_selection(profiles):
    manager, path = profiles
    reinitialize = AsyncMock(side_effect=[RuntimeError("failed"), True])
    state = LocalStateService(SimpleNamespace(api_service=SimpleNamespace(
        reinitialize_provider=reinitialize
    )), manager)

    with pytest.raises(ProfileActivationError):
        await state.set_active_profile("other", persist=True)

    assert manager.active_profile_name == "work"
    assert saved(path) == "work"


@pytest.mark.asyncio
async def test_retry_and_repeated_session_switches_do_not_save(profiles, monkeypatch):
    manager, path = profiles
    select = manager.set_active_profile
    attempts = 0

    def fail_once(name, persist=True, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return False
        return select(name, persist=persist, **kwargs)

    monkeypatch.setattr(manager, "set_active_profile", fail_once)
    state = LocalStateService(None, manager)
    await state.set_active_profile("other")
    await state.set_active_profile("other")
    assert attempts == 3
    assert manager.active_profile_name == "other"
    assert saved(path) == "work"


@pytest.mark.asyncio
async def test_missing_profile_does_not_change_saved_selection(profiles):
    manager, path = profiles
    with pytest.raises(ValueError, match="profile not found"):
        await LocalStateService(None, manager).set_active_profile("missing")
    assert manager.active_profile_name == "work"
    assert saved(path) == "work"
