"""Picker actions must accept the row ID sent by the web client."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kollabor.panels import profiles, providers


class Config:
    def get(self, key, default=None):
        return default


@pytest.mark.asyncio
async def test_profiles_panel_uses_selected_row_id(monkeypatch):
    config = Config()
    manager = SimpleNamespace(config=config)
    selected = []
    monkeypatch.setattr(
        profiles,
        "cycle_job",
        lambda config, job, name, profile_manager: selected.append(name) or "use",
    )
    monkeypatch.setattr(
        profiles,
        "_loadout_manager",
        lambda ctx: SimpleNamespace(list_loadouts=lambda: []),
    )
    ctx = SimpleNamespace(_config=config, _profile_manager=manager)

    result = await profiles.ProfilesPanel().act(
        ctx, "default", {"id": "Model A"}
    )

    assert result["ok"] is True
    assert selected == ["Model A"]


@pytest.mark.asyncio
async def test_providers_panel_uses_selected_row_id(monkeypatch):
    config = Config()
    profile = SimpleNamespace(name="conn")
    manager = SimpleNamespace(get_profile=lambda name: profile if name == "conn" else None)
    removed = []
    monkeypatch.setattr(
        providers,
        "remove_provider",
        lambda config, manager, name, confirm=False: removed.append(name) or ["Model A"],
    )
    ctx = SimpleNamespace(_config=config, _profile_manager=manager)

    result = await providers.ProvidersPanel().act(ctx, "remove", {"id": "conn"})

    assert removed == ["conn"]
    assert "Confirm removal" in result["message"]
