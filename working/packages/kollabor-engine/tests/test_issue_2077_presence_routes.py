"""Regressions for presence scans in async engine routes (#2077)."""

import asyncio
import threading
from types import SimpleNamespace

import kollabor_engine.routes.teams as teams
import kollabor_engine.routes.workspaces as workspaces
import pytest
from starlette.requests import Request

import plugins.hub.rosters as rosters


@pytest.mark.asyncio
async def test_workspaces_presence_lookup_keeps_event_loop_responsive(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()

    def slow_lookup(*_args, **_kwargs):
        loop.call_soon_threadsafe(canary.set)
        threading.Event().wait(0.08)
        return []

    monkeypatch.setattr(workspaces.HubBridge, "get_agents", slow_lookup)
    monkeypatch.setattr(workspaces, "_stored", lambda: [])
    monkeypatch.setattr(workspaces, "get_session_registry", lambda: {})

    await workspaces.list_workspaces()

    assert canary.is_set(), "workspaces presence lookup blocked event-loop callbacks"


@pytest.mark.asyncio
async def test_team_launch_presence_lookup_keeps_event_loop_responsive(
    monkeypatch, tmp_path
):
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()

    def slow_lookup(*_args, **_kwargs):
        loop.call_soon_threadsafe(canary.set)
        threading.Event().wait(0.08)
        return [{"identity": "worker", "project": str(tmp_path)}]

    team = SimpleNamespace(name="crew", lead="worker")
    member = SimpleNamespace(
        persona=SimpleNamespace(name="worker", roster=None, profile=None), profile=None, agent=None
    )
    monkeypatch.setattr(teams._bridge, "get_agents", slow_lookup)
    monkeypatch.setattr(teams, "folder_of", lambda _workspace: str(tmp_path))
    monkeypatch.setattr(
        teams, "load", lambda _folder: SimpleNamespace(teams={"crew": team})
    )
    monkeypatch.setattr(rosters, "effective_team", lambda current, **_kwargs: (current, []))
    monkeypatch.setattr(rosters, "team_launch_order", lambda _team: [member])
    monkeypatch.setattr(rosters, "team_member_prompt", lambda *_args: "")
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/teams/crew/launch",
            "raw_path": b"/teams/crew/launch",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 123),
        }
    )

    result = await teams.launch_team(
        "crew", teams.LaunchTeamRequest(workspace=str(tmp_path)), request
    )

    assert result["skipped"] == [{"persona": "worker", "reason": "live"}]
    assert canary.is_set(), "team presence lookup blocked event-loop callbacks"
