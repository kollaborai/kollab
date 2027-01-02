"""The engine's answer names the project file that kept its older copy of a provider (#3604)."""

import asyncio
from types import SimpleNamespace

import kollabor_engine.routes.profiles as routes
import pytest

from kollabor_ai import LLMProfile


@pytest.mark.parametrize("kept", [None, "/project/.kollab/config.json"])
@pytest.mark.parametrize("call", ["create", "update"])
def test_the_answer_names_the_file_only_when_it_kept_old_values(monkeypatch, call, kept):
    team = LLMProfile(name="team", provider="custom", model="one", base_url="http://127.0.0.1:9/v1")
    manager = SimpleNamespace(
        folder_kept_old=None, get_profile=lambda name: team if call == "update" else None, DEFAULT_PROFILES={}
    )

    def save(*_args, **_kwargs):
        manager.folder_kept_old = kept
        return True

    manager.add_profile = manager.update_profile = save
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    if call == "create":
        answer = asyncio.run(routes.create_profile(routes.CreateProfileRequest(
            name="team", provider="custom", model="one", base_url="http://127.0.0.1:9/v1")))
    else:
        answer = asyncio.run(routes.update_profile("team", routes.UpdateProfileRequest(model="two")))

    assert answer.get("folder_kept_old") == kept
    assert ("folder_kept_old" in answer) is (kept is not None)
