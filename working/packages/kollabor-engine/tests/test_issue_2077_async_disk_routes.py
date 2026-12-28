"""Disk-backed engine route work must stay off the event loop (#2077)."""

import asyncio
import threading
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import agent_types, agents, rosters, teams


async def _assert_slow_work_off_loop(monkeypatch, target, attribute, result, invoke):
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []

    def slow(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append(canary.is_set() and threading.get_ident() != loop_thread)
        return result

    monkeypatch.setattr(target, attribute, slow)
    asyncio.get_running_loop().call_later(0.01, canary.set)
    await invoke()
    assert observed and all(observed), f"{attribute} blocked the event loop"


@pytest.mark.asyncio
async def test_agent_type_listing_offloads_visible_agent_metadata_scan(monkeypatch):
    await _assert_slow_work_off_loop(
        monkeypatch,
        agent_types,
        "_effective_type_counts",
        {},
        lambda: agent_types.list_agent_types(None),
    )


@pytest.mark.asyncio
async def test_roster_listing_offloads_library_load(monkeypatch):
    monkeypatch.setattr(rosters, "folder_of", lambda _workspace: "/tmp")
    from plugins.hub import rosters as roster_library

    monkeypatch.setattr(roster_library, "folder_roster_name", lambda _folder: "gems")
    await _assert_slow_work_off_loop(
        monkeypatch,
        rosters,
        "load",
        SimpleNamespace(rosters={}, problems=[]),
        lambda: rosters.list_rosters(None),
    )


@pytest.mark.asyncio
async def test_team_listing_offloads_library_load(monkeypatch):
    monkeypatch.setattr(teams, "folder_of", lambda _workspace: "/tmp")
    await _assert_slow_work_off_loop(
        monkeypatch,
        teams,
        "load",
        SimpleNamespace(teams={}, problems=[]),
        lambda: teams.list_teams(None),
    )


@pytest.mark.asyncio
async def test_gem_appearance_listing_offloads_config_reads(monkeypatch):
    monkeypatch.setattr(agents, "crew_names", lambda: set())
    await _assert_slow_work_off_loop(
        monkeypatch,
        agents,
        "load_appearance",
        {},
        agents.get_gem_appearance,
    )


@pytest.mark.asyncio
async def test_profile_listing_offloads_profile_store_reads(monkeypatch):
    from kollabor_engine.routes import profiles

    class Manager:
        active_profile_name = "default"

        def list_profiles(self):
            return []

        def get_unavailable_models(self, _name):
            return []

        def get_invalid_profiles(self):
            return {}

    manager = Manager()
    monkeypatch.setattr(profiles, "_folder_profile_manager", lambda _workspace: manager)
    monkeypatch.setattr(profiles, "_default_loadout", lambda *_args: None)
    await _assert_slow_work_off_loop(
        monkeypatch,
        manager,
        "list_profiles",
        [],
        lambda: profiles.list_profiles(""),
    )
