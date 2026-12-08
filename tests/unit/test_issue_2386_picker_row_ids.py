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
    profile = SimpleNamespace(
        name="conn",
        command=(),
        get_provider=lambda: "openai",
        get_endpoint=lambda: "",
    )
    state = {"profile": profile}
    manager = SimpleNamespace(
        get_profile=lambda name: state["profile"] if name == "conn" else None
    )
    monkeypatch.setattr(
        providers,
        "provider_profiles",
        lambda manager: [state["profile"]] if state["profile"] else [],
    )
    monkeypatch.setattr(
        providers,
        "get_jobs",
        lambda config: {
            job: SimpleNamespace(use="", fallback="") for job in providers.JOBS
        },
    )

    class Loadouts:
        def __init__(self, *args, **kwargs):
            pass

        def models_for_profile(self, profile):
            return []

        def get(self, name):
            return None

    monkeypatch.setattr(providers, "LoadoutManager", Loadouts)
    removed = []
    monkeypatch.setattr(
        providers,
        "remove_provider",
        lambda config, manager, name, confirm=False: (
            removed.append((name, confirm)),
            state.update(profile=None),
            ["Model A"],
        )[-1],
    )
    ctx = SimpleNamespace(_config=config, _profile_manager=manager)

    result = await providers.ProvidersPanel().act(ctx, "remove", {"id": "conn"})

    assert removed == [("conn", True)]
    assert result["ok"] is True


@pytest.mark.asyncio
async def test_provider_remove_action_confirms_then_removes(monkeypatch):
    profile = SimpleNamespace(
        name="conn",
        command=(),
        get_provider=lambda: "openai",
        get_endpoint=lambda: "",
    )
    state = {"profile": profile}
    manager = SimpleNamespace(
        get_profile=lambda name: state["profile"] if name == "conn" else None
    )
    monkeypatch.setattr(
        providers,
        "provider_profiles",
        lambda manager: [state["profile"]] if state["profile"] else [],
    )
    monkeypatch.setattr(
        providers,
        "get_jobs",
        lambda config: {
            job: SimpleNamespace(use="", fallback="") for job in providers.JOBS
        },
    )

    class Loadouts:
        def __init__(self, *args, **kwargs):
            pass

        def models_for_profile(self, profile):
            return []

        def get(self, name):
            return None

    monkeypatch.setattr(providers, "LoadoutManager", Loadouts)
    removed = []
    monkeypatch.setattr(
        providers,
        "remove_provider",
        lambda config, manager, name, confirm=False: (
            removed.append((name, confirm)),
            state.update(profile=None),
            ["Model A"],
        )[-1],
    )
    ctx = SimpleNamespace(_config=Config(), _profile_manager=manager)
    panel = providers.ProvidersPanel()

    description = await panel.describe(ctx, {})
    result = await panel.act(ctx, "remove", {"id": "conn"})

    action = next(item for item in description["row_actions"] if item["id"] == "remove")
    assert action["confirm"]
    assert removed == [("conn", True)]
    assert result["ok"] is True
