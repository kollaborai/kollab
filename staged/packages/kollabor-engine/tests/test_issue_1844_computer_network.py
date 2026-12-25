"""Use This Computer's Network: a folder joins its computer's network in one click (#1844).

docs/specs/computer-network-membership.md, "One-click join (engine)".
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

CODE = "ABCD-2345"
OURS = "0f" * 16
THEIRS = "1e" * 16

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


def _row(offer_id: str, enrollment_id: str) -> dict:
    return {
        "enrollment_id": enrollment_id,
        "device": "kollab",
        "fingerprint": "7a7a-1b1b",
        "categories": [],
        "offer_id": offer_id,
    }


@pytest_asyncio.fixture
async def client():
    from kollabor_engine.server import create_app  # type: ignore[import-not-found]

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        yield ac


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Polls check once: no test sleeps."""
    import kollabor_engine.routes.panels as panels  # type: ignore[import-not-found]

    monkeypatch.setattr(panels, "_POLL_SECONDS", 0)
    monkeypatch.setattr(panels, "_REQUEST_WAIT_SECONDS", 0)
    monkeypatch.setattr(panels, "_APPROVAL_WAIT_SECONDS", 0)
    monkeypatch.setattr(panels, "apply_profile_mirror", lambda *a, **k: None)


@pytest.fixture
def folder(monkeypatch):
    from kollabor_engine.server import get_session_registry  # type: ignore[import-not-found]

    from plugins.hub.halt_context import HaltContext

    monkeypatch.setattr(HaltContext, "hub_halt_snapshot", AsyncMock(return_value={"counts": True}))

    registry = get_session_registry()
    added = []

    def _make(sid, path, panel, *, device="", **state):
        holder = {"panel": panel}

        async def get_panel(name, params):
            return holder["panel"] if name == "connect" else {"panel": name}

        state.setdefault("get_panel", AsyncMock(side_effect=get_panel))
        state.setdefault("panel_action", AsyncMock(return_value={"ok": True}))
        state.setdefault(
            "get_active_profile", AsyncMock(return_value=SimpleNamespace(name="", model="", effort=None))
        )
        session = SimpleNamespace(
            session_id=sid, alive=True, profile=None, workspace=path, device=device,
            state=SimpleNamespace(**state), holder=holder,
        )
        registry[sid] = session
        added.append(sid)
        return session

    yield _make
    for sid in added:
        registry.pop(sid, None)


def _home(folder, **state):
    state.setdefault(
        "hub_connect_snapshot",
        AsyncMock(return_value={"domain": "kollabor.ai", "network": "home-net", "requests": [_row(OURS, "e1")]}),
    )
    state.setdefault(
        "hub_enrollment_offer",
        AsyncMock(return_value={"status": "offered", "offer_id": OURS, "expires_at": "9999999999", "code": CODE}),
    )
    state.setdefault("hub_connect_decide", AsyncMock(return_value=""))
    return folder("sess_home", "/Users/me", _networked("home-net"), **state)


def _new(folder, panel=NO_NETWORK, **state):
    state.setdefault("hub_enroll", AsyncMock(return_value={"status": "pending", "receipt_id": "r1"}))
    state.setdefault("hub_enroll_status", AsyncMock(return_value={"status": "approved"}))
    return folder("sess_new", "/Users/me/dev/kollab", panel, **state)


ACTION = "/sessions/sess_new/panels/connect/actions/use_computer_network:sess_home"


class TestOffered:
    @pytest.mark.asyncio
    async def test_a_folder_with_no_network_is_offered_its_computers_network(self, client, folder):
        _home(folder)
        _new(folder)

        body = (await client.get("/sessions/sess_new/panels/connect")).json()

        first = body["toolbar_actions"][0]
        assert first == {"id": "use_computer_network:sess_home", "label": "Use This Computer's Network"}
        assert [a["id"] for a in body["toolbar_actions"][1:]] == ["new_network", "join"]
        assert body["notice"] == "This folder is not on a network yet. This computer is on home-net."

    @pytest.mark.asyncio
    async def test_a_folder_already_on_a_network_is_not_offered(self, client, folder):
        _home(folder)
        _new(folder, _networked("work-net"))

        body = (await client.get("/sessions/sess_new/panels/connect")).json()

        assert not any(a["id"].startswith("use_computer_network") for a in body["toolbar_actions"])

    @pytest.mark.asyncio
    async def test_nothing_is_offered_when_no_other_folder_runs_a_network(self, client, folder):
        _new(folder)
        folder("sess_same", "/Users/me/dev/kollab", _networked("home-net"))  # same folder
        folder("sess_remote", "/srv", _networked("home-net"), device="server")  # another computer
        folder("sess_ro", "/Users/me", {**_networked("home-net"), "read_only": True})

        body = (await client.get("/sessions/sess_new/panels/connect")).json()

        assert body == NO_NETWORK

    @pytest.mark.asyncio
    async def test_two_networks_get_one_button_each(self, client, folder):
        _home(folder)
        folder("sess_work", "/Users/me/work", _networked("work-net"))
        folder("sess_home2", "/Users/me/other", _networked("home-net"))  # same network: once
        _new(folder)

        body = (await client.get("/sessions/sess_new/panels/connect")).json()

        uses = [a for a in body["toolbar_actions"] if a["id"].startswith("use_computer_network")]
        assert [a["label"] for a in uses] == ["Use home-net", "Use work-net"]
        assert body["notice"].endswith("This computer is on home-net, work-net.")

    @pytest.mark.asyncio
    async def test_distinct_networks_with_the_same_name_get_distinct_buttons(self, client, folder):
        folder("sess_relay_a", "/Users/me/a", _networked("shared", "relay-a.example"))
        folder("sess_relay_b", "/Users/me/b", _networked("shared", "relay-b.example"))
        _new(folder)

        body = (await client.get("/sessions/sess_new/panels/connect")).json()

        uses = [a for a in body["toolbar_actions"] if a["id"].startswith("use_computer_network")]
        assert [a["label"] for a in uses] == [
            "Use shared (relay-a.example)",
            "Use shared (relay-b.example)",
        ]


class TestJoin:
    @pytest.mark.asyncio
    async def test_one_click_joins_and_accepts_only_its_own_request(self, client, folder):
        home = _home(folder)
        home.state.hub_connect_snapshot.return_value = {
            "domain": "kollabor.ai",
            "requests": [_row(THEIRS, "e-theirs"), _row(OURS, "e-ours")],
        }
        new = _new(folder)

        async def joined(*_):
            new.holder["panel"] = _networked("home-net")
            return {"status": "approved"}

        new.state.hub_enroll_status.side_effect = joined

        response = await client.post(ACTION, json={})

        body = response.json()
        assert response.status_code == 200 and body["ok"] is True
        assert body["message"] == "Joined home-net."
        assert body["panel"] == _networked("home-net")
        home.state.hub_enrollment_offer.assert_awaited_once_with("kollabor.ai")
        new.state.hub_enroll.assert_awaited_once_with("kollabor.ai", CODE)
        home.state.hub_connect_decide.assert_awaited_once_with("e-ours", "accept")
        assert CODE not in response.text and OURS not in response.text

    @pytest.mark.asyncio
    async def test_an_offer_that_fails_sends_nothing(self, client, folder):
        home = _home(folder, hub_enrollment_offer=AsyncMock(return_value={"error": "x", "reason": "rate limited"}))
        new = _new(folder)

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"] == "Could not create a join code in me: rate limited."
        new.state.hub_enroll.assert_not_awaited()
        home.state.hub_connect_decide.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_request_that_was_not_sent_is_said(self, client, folder):
        home = _home(folder)
        _new(folder, hub_enroll=AsyncMock(return_value={"error": "connect request could not be submitted"}))

        body = (await client.post(ACTION, json={})).json()

        assert body == {**body, "ok": False, "message": "This folder could not send its join request."}
        home.state.hub_connect_decide.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_request_that_never_arrives_is_never_accepted(self, client, folder):
        home = _home(folder)
        home.state.hub_connect_snapshot.return_value = {"domain": "kollabor.ai", "requests": [_row(THEIRS, "e2")]}
        _new(folder)

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"] == "home-net did not receive this folder's request. Try again, or use a join code."
        home.state.hub_connect_decide.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_an_older_daemon_without_offer_ids_is_never_guessed(self, client, folder):
        home = _home(folder)
        home.state.hub_connect_snapshot.return_value = {"domain": "kollabor.ai", "requests": [_row("", "e3")]}
        _new(folder)

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"].endswith("Update kollab in me.")
        home.state.hub_connect_decide.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_refused_accept_is_said(self, client, folder):
        _home(folder, hub_connect_decide=AsyncMock(return_value="the request expired"))
        _new(folder)

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"] == "Could not accept this folder in me: the request expired."

    @pytest.mark.asyncio
    async def test_a_slow_approval_says_it_is_still_connecting(self, client, folder):
        _home(folder)
        _new(folder, hub_enroll_status=AsyncMock(return_value={"status": "pending", "receipt_id": "r1"}))

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is True
        assert body["message"] == "Accepted in me. This folder is still connecting; reopen Network in a moment."

    @pytest.mark.asyncio
    async def test_a_folder_already_on_a_network_does_not_join_again(self, client, folder):
        home = _home(folder)
        _new(folder, _networked("work-net"))

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"] == "This folder is already on a network."
        home.state.hub_enrollment_offer.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_network_that_stopped_is_said(self, client, folder):
        _new(folder)

        body = (await client.post(ACTION, json={})).json()

        assert body["ok"] is False
        assert body["message"] == "That network is no longer running on this computer."
