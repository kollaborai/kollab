"""Observable contracts across Hub, relay, permissions and session creation."""

from itertools import product

import httpx
import pytest
from fastapi import FastAPI

from kollabor.llm.permissions.attach_bridge import resolution_event
from plugins.hub.delivery import DeliveryPolicy, SenderContext
from plugins.hub.relay_backend import InMemoryBackend, PeerRecord, RelayLimits


def test_hub_routing_and_wake_agree() -> None:
    # Ordinary senders. A remote origin takes precedence over folder equality.
    routes = {
        "approved": ("deliver",) * 4,
        "auto_approved": ("deliver",) * 4,
        "rejected": ("reject",) * 4,
        "unknown": ("reject", "deliver", "quarantine", "quarantine"),
    }
    for approval, expected in routes.items():
        for (remote, same), mode in zip(product((False, True), repeat=2), expected, strict=True):
            context = SenderContext("blue", False, False, remote, approval, same)
            decision = DeliveryPolicy().decide_sender(context)
            assert (decision.mode, decision.wake_allowed) == (mode, mode == "deliver"), context


@pytest.mark.asyncio
async def test_relay_reconnect_schedules() -> None:
    """Exhaust every four-step schedule including duplicate joins and stale leaves."""
    peers = [PeerRecord("a" * 64, name, "node", name) for name in ("old", "new")]
    actions = list(product(("join", "leave"), peers))
    for trace in product(actions, repeat=4):
        backend = InMemoryBackend("node", RelayLimits())
        owner = None
        for step, (action, peer) in enumerate(trace, 1):
            prefix = trace[:step]
            if action == "join":
                error, _ = await backend.register_room("room", peer)
                assert error == ("duplicate_identity" if owner else None), prefix
                owner = owner or peer
            else:
                removed, _ = await backend.remove_peer("room", peer)
                assert removed is (owner == peer), prefix
                if removed:
                    owner = None
            assert await backend.locate(peer.key) == ((owner, "room") if owner else None), prefix
            members, _ = await backend.list_room("room")
            assert members == ([owner] if owner else []), prefix


@pytest.mark.parametrize("kind", ["allow_once", "reject_once", "allow_always", "reject_always"])
def test_permission_broadcast_keeps_the_offered_choice_and_owner(kind: str) -> None:
    # Vendor option IDs may coincide with a native control of the opposite meaning.
    allow = kind.startswith("allow")
    choice = "DENY" if allow else "APPROVE_ONCE"
    owner = {"permission_id": "p", "turn_id": "t", "generation": 0, "request_id": "r", "thread_id": "h"}
    event = resolution_event(
        "tool", choice, {**owner, "acp_options": [{"kind": kind, "optionId": choice}]}
    )
    assert event["type"] == ("permission_granted" if allow else "permission_denied")
    assert event["tool_id"] == "tool"
    assert owner.items() <= event.items()
    assert event.get("vendor_saved", False) is kind.endswith("always")
    assert event.get("scope") == ("once" if kind == "allow_once" else None)


@pytest.mark.asyncio
async def test_session_post_never_starts_a_local_daemon_for_a_remote_name(monkeypatch) -> None:
    """Replay #2311 at the HTTP boundary. Only discovery and daemon I/O are offline."""
    from kollabor_engine import server
    from kollabor_engine.routes import sessions

    started = []

    class LocalSession:
        def __init__(self, session_id, **kwargs):
            self.session_id = session_id

        async def initialize(self):
            started.append(self.session_id)

        def to_dict(self):
            return {"session_id": self.session_id}

    monkeypatch.setattr(server, "_sessions", {})
    monkeypatch.setattr(server.HubBridge, "discover_sessions", lambda self, **kwargs: [])
    monkeypatch.setattr(sessions, "EngineSession", LocalSession)
    app = FastAPI()
    app.include_router(sessions.router)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        credentials = {"api_key": "offline", "model": "offline"}
        for name in ("blue@my mac", "@box", "blue@", "blue@box.local"):
            response = await client.post("/sessions", json={"session_id": name, "credentials": credentials})
            assert (response.status_code, started) == (400, []), name
        response = await client.post("/sessions", json={"session_id": "blue", "credentials": credentials})
        assert response.status_code == 200
        assert response.json()["session_id"] == "blue"
        assert started == ["blue"]
