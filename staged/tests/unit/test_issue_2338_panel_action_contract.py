"""Picker panels expose the action shape and ids their handlers support."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor.panels import profiles as profiles_panel
from kollabor.panels import providers as providers_panel


class Config:
    def get(self, key, default=None):
        return default


@pytest.mark.asyncio
async def test_profiles_and_providers_actions_match_picker_contract(monkeypatch):
    item = SimpleNamespace(
        name="Model A", model="model-a", provider_profile="provider-a", effort=""
    )
    loadouts = SimpleNamespace(list_loadouts=lambda: [item])
    monkeypatch.setattr(profiles_panel, "_loadout_manager", lambda ctx: loadouts)
    profile_manager = SimpleNamespace(
        config=Config(), list_profiles=lambda: [], get_profile=lambda name: None
    )
    ctx = SimpleNamespace(_config=profile_manager.config, _profile_manager=profile_manager)

    profiles = await profiles_panel.ProfilesPanel().describe(ctx, {})
    providers = await providers_panel.ProvidersPanel().describe(ctx, {})

    assert [action["id"] for action in profiles["row_actions"]] == [
        "default",
        "voice",
        "utility",
    ]
    assert profiles["toolbar_actions"] == []
    assert [action["id"] for action in providers["row_actions"]] == [
        "edit",
        "remove",
    ]
    assert [action["id"] for action in providers["toolbar_actions"]] == ["add"]
