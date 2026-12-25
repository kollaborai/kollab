"""Provider profile updates report persistence failures and preserve state (#2815)."""

import copy

import pytest
from fastapi import HTTPException

from kollabor_ai import LLMProfile, ProfileManager


def _manager():
    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {
        "work": LLMProfile(
            name="work", provider="openai", model="gpt-4", description="before"
        )
    }
    manager._invalid_profile_errors = {}
    manager._active_profile_name = "default"
    manager._pending_active_profile = None
    return manager


def test_update_without_active_profile_name_still_succeeds():
    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {
        "work": LLMProfile(
            name="work", provider="openai", model="gpt-4", description="before"
        )
    }

    assert (
        manager.update_profile("work", description="after", save_to_config=False)
        is True
    )
    assert manager._profiles["work"].description == "after"


@pytest.mark.asyncio
async def test_update_write_failure_returns_safe_error_and_preserves_profile(
    monkeypatch,
):
    import kollabor_engine.routes.profiles as routes

    manager = _manager()
    original = copy.deepcopy(manager.get_profile("work"))
    saved = {"work": copy.deepcopy(original)}
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    monkeypatch.setattr(manager, "save_profile_values_to_config", lambda _profile, **_kwargs: False)

    with pytest.raises(HTTPException) as error:
        await routes.update_profile(
            "work",
            routes.UpdateProfileRequest(new_name="renamed", description="after"),
        )

    assert error.value.status_code == 500
    assert error.value.detail == "Profile 'work' could not be updated"
    assert manager.get_profile("work") == original
    assert manager.get_profile("renamed") is None
    assert saved == {"work": original}


@pytest.mark.asyncio
async def test_provisioned_profile_rename_returns_client_error(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    manager = _manager()
    manager.get_profile("work").is_provisioned = True
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)

    with pytest.raises(HTTPException) as error:
        await routes.update_profile(
            "work", routes.UpdateProfileRequest(new_name="renamed")
        )

    assert error.value.status_code == 400
    assert error.value.detail == "Provisioned profile identity and authentication are fixed"
    assert manager.get_profile("work").name == "work"
    assert manager.get_profile("renamed") is None


@pytest.mark.asyncio
async def test_successful_update_still_persists_and_returns_success(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    manager = _manager()
    saved = []

    def save(profile):
        saved.append(copy.deepcopy(profile))
        return True

    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    monkeypatch.setattr(manager, "save_profile_values_to_config", save)

    response = await routes.update_profile(
        "work", routes.UpdateProfileRequest(description="after")
    )

    assert response["updated"] is True
    assert manager.get_profile("work").description == "after"
    assert len(saved) == 1
    assert saved[0].description == "after"


def test_manager_create_failure_does_not_leave_unsaved_profile(monkeypatch):
    manager = _manager()
    monkeypatch.setattr(manager, "save_profile_values_to_config", lambda _profile, **_kwargs: False)

    profile = manager.create_profile(
        "unsaved", provider="openai", model="gpt-4", save_to_config=True
    )

    assert profile is None
    assert manager.get_profile("unsaved") is None
