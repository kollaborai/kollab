"""HTTP contract for the per-session context threshold control (#2114)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def app():
    from kollabor_engine.server import create_app

    return create_app()


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def register_session():
    from kollabor_engine.server import get_session_registry

    registry = get_session_registry()
    added = []

    def register(session_id="threshold", **attrs):
        state = attrs.pop("state", None)
        values = {
            "alive": True,
            "state": state,
            "daemon": SimpleNamespace(state=state),
            "profile": SimpleNamespace(provider="anthropic"),
            "acp_usage": {},
        }
        values.update(attrs)
        registry[session_id] = SimpleNamespace(**values)
        added.append(session_id)
        return registry[session_id]

    yield register
    for session_id in added:
        registry.pop(session_id, None)


def snapshot(**overrides):
    return {
        "available": True,
        "current_prompt_tokens": 32_000,
        "current_prompt_tokens_estimated": False,
        "model_context_window_tokens": 200_000,
        "hard_cap_tokens": 180_000,
        "automatic_compaction_threshold_tokens": 150_000,
        "threshold_source": "session",
        "automatic_compaction_enabled": True,
        "compaction_status": "idle",
        **overrides,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["session", "loadout"])
async def test_threshold_route_returns_context_response_for_both_scopes(client, register_session, scope):
    current = snapshot()

    async def get_snapshot():
        return current

    async def set_threshold(tokens, selected_scope):
        current.update(
            automatic_compaction_threshold_tokens=tokens,
            threshold_source=selected_scope,
        )
        return current

    state = SimpleNamespace(
        get_context_compaction_snapshot=AsyncMock(side_effect=get_snapshot),
        set_context_threshold=AsyncMock(side_effect=set_threshold),
    )
    register_session(state=state)

    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 155_000, "scope": scope})

    assert response.status_code == 200
    assert response.json() == {
        "used": 32_000,
        "window": 200_000,
        "hard_cap": 180_000,
        "threshold": 155_000,
        "threshold_source": scope,
        "estimated": False,
        "status": "idle",
        "source": "daemon",
        "enabled": True,
    }
    state.set_context_threshold.assert_awaited_once_with(155_000, scope)


@pytest.mark.asyncio
async def test_context_get_includes_enabled(client, register_session):
    register_session(state=SimpleNamespace(get_context_compaction_snapshot=AsyncMock(return_value=snapshot())))
    response = await client.get("/sessions/threshold/context")
    assert response.status_code == 200
    assert response.json()["enabled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("tokens", [39_999, 180_001, "150000", True])
async def test_threshold_route_rejects_values_outside_integer_range(client, register_session, tokens):
    state = SimpleNamespace(get_context_compaction_snapshot=AsyncMock(return_value=snapshot()))
    register_session(state=state)
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": tokens, "scope": "session"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_threshold_route_rejects_other_scope(client, register_session):
    register_session(state=SimpleNamespace(get_context_compaction_snapshot=AsyncMock(return_value=snapshot())))
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "global"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_threshold_route_returns_404_for_unknown_session(client):
    response = await client.put("/sessions/missing/context/threshold", json={"tokens": 50_000, "scope": "session"})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_threshold_route_returns_409_when_daemon_is_stopped(client, register_session):
    register_session(alive=False, state=None, daemon=None)
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "session"})
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_threshold_route_returns_409_for_acp(client, register_session):
    register_session(profile=SimpleNamespace(provider="acp"))
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "session"})
    assert response.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["unavailable", "unknown_window"])
async def test_threshold_route_returns_409_without_available_known_snapshot(client, register_session, status):
    data = snapshot(available=False) if status == "unavailable" else snapshot(model_context_window_tokens=None)
    state = SimpleNamespace(get_context_compaction_snapshot=AsyncMock(return_value=data))
    register_session(state=state)
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "session"})
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_threshold_route_returns_409_when_compaction_is_disabled(
    client, register_session
):
    state = SimpleNamespace(
        get_context_compaction_snapshot=AsyncMock(
            return_value=snapshot(automatic_compaction_enabled=False)
        ),
        set_context_threshold=AsyncMock(return_value=snapshot()),
    )
    register_session(state=state)
    response = await client.put(
        "/sessions/threshold/context/threshold",
        json={"tokens": 50_000, "scope": "session"},
    )
    assert response.status_code == 409
    state.set_context_threshold.assert_not_awaited()


@pytest.mark.asyncio
async def test_threshold_route_returns_409_without_active_loadout(client, register_session):
    state = SimpleNamespace(
        get_context_compaction_snapshot=AsyncMock(return_value=snapshot()),
        set_context_threshold=AsyncMock(side_effect=ValueError("No active loadout")),
    )
    register_session(state=state)
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "loadout"})
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_threshold_route_returns_500_when_loadout_save_fails(client, register_session):
    state = SimpleNamespace(
        get_context_compaction_snapshot=AsyncMock(return_value=snapshot()),
        set_context_threshold=AsyncMock(side_effect=RuntimeError("Loadout threshold save failed")),
    )
    register_session(state=state)
    response = await client.put("/sessions/threshold/context/threshold", json={"tokens": 50_000, "scope": "loadout"})
    assert response.status_code == 500
