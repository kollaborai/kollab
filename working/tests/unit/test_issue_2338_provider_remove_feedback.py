"""A rejected provider removal must stay visible to the terminal user."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor_tui.key_parser import KeyPress
from plugins.altview.providers_altview import ProvidersAltView


class _Config:
    def get(self, key, default=None):
        return default

    def save_keys(self, changes):
        return False


@pytest.mark.asyncio
async def test_confirmed_provider_removal_reports_persistence_failure():
    profile = SimpleNamespace(
        name="conn",
        provider="openai",
        get_provider=lambda: "openai",
        get_api_key=lambda: "test-key",
        get_endpoint=lambda: "https://api.example",
        get_model=lambda: "model-a",
    )
    manager = SimpleNamespace(
        config=_Config(),
        list_profiles=lambda: [profile],
        get_profile=lambda name: profile if name == profile.name else None,
        get_active_profile=lambda: None,
    )
    view = ProvidersAltView()
    view.set_context(profile_manager=manager)
    view._items = [profile]

    await view.handle_input(KeyPress(name="d", code=100, char="d"))
    await view.handle_input(KeyPress(name="y", code=121, char="y"))

    assert manager.get_profile("conn") is profile
    assert "Could not remove" in view._note
