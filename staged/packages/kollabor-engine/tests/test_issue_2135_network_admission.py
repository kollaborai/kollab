"""One-click same-computer joins require a live counting sponsor (#2135)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import panels

NO_NETWORK = {
    "panel": "connect",
    "kind": "picker",
    "summary": [],
    "notice": "This folder is not on a network yet.",
    "toolbar_actions": [
        {"id": "new_network", "label": "Start a New Network"},
        {"id": "join", "label": "Join With a Code"},
    ],
}


def _networked(name: str, domain: str = "kollabor.ai") -> dict:
    return {
        "panel": "connect",
        "kind": "picker",
        "summary": [{"label": "Network", "value": f"{name}  via {domain}"}],
        "toolbar_actions": [{"id": "halt", "label": "Halt and Resume"}],
    }


def _session(sid: str, path: str, *, panel: dict) -> SimpleNamespace:
    async def get_panel(name: str, _params: dict) -> dict:
        return panel if name == "connect" else {"panel": name}

    state = SimpleNamespace(
        get_panel=AsyncMock(side_effect=get_panel),
    )
    return SimpleNamespace(
        session_id=sid,
        alive=True,
        device="",
        workspace=path,
        state=state,
    )


@pytest.fixture
def sessions(monkeypatch):
    registry: dict[str, SimpleNamespace] = {}
    snapshots: dict[str, dict | Exception] = {}
    snapshot_calls: list[str] = []

    class FakeHaltContext:
        def __init__(self, folder: str):
            self.folder = folder

        async def hub_halt_snapshot(self):
            snapshot_calls.append(self.folder)
            result = snapshots[self.folder]
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(panels, "get_session_registry", lambda: registry)
    monkeypatch.setattr("plugins.hub.halt_context.HaltContext", FakeHaltContext)

    current = _session("new-folder", "/work/new", panel=NO_NETWORK)
    registry[current.session_id] = current

    def add(sid: str, path: str, *, panel: dict, counts: bool):
        owner = _session(sid, path, panel=panel)
        snapshots[path] = {"counts": counts}
        registry[sid] = owner
        return owner

    return current, add, snapshots, snapshot_calls


@pytest.mark.asyncio
async def test_non_counting_owner_is_not_offered(sessions):
    current, add, _, snapshot_calls = sessions
    add("opted-out", "/work/owner", panel=_networked("home-net"), counts=False)

    result = await panels._with_computer_networks(current, NO_NETWORK)

    assert result == NO_NETWORK
    assert snapshot_calls == ["/work/owner"]


@pytest.mark.asyncio
async def test_eligible_sibling_owns_offer_when_first_same_network_owner_cannot_admit(sessions):
    current, add, _, snapshot_calls = sessions
    add("opted-out", "/work/owner-a", panel=_networked("home-net"), counts=False)
    add("counting", "/work/owner-b", panel=_networked("home-net"), counts=True)

    result = await panels._with_computer_networks(current, NO_NETWORK)

    assert result["toolbar_actions"][0] == {
        "id": "use_computer_network:counting",
        "label": "Use This Computer's Network",
    }
    assert snapshot_calls == ["/work/owner-a", "/work/owner-b"]


@pytest.mark.asyncio
async def test_unavailable_admission_snapshot_is_not_treated_as_authority(sessions):
    current, add, snapshots, snapshot_calls = sessions
    add("unavailable", "/work/owner", panel=_networked("home-net"), counts=True)
    snapshots["/work/owner"] = RuntimeError("owner state unavailable")

    result = await panels._with_computer_networks(current, NO_NETWORK)

    assert result == NO_NETWORK
    assert snapshot_calls == ["/work/owner"]
