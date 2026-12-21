"""Issue #1681: the engine exposes per-session context and Compact Now."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def app():
    from kollabor_engine.server import create_app  # type: ignore[import-not-found]

    return create_app()


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


@pytest.fixture
def register_session():
    from kollabor_engine.server import get_session_registry  # type: ignore[import-not-found]

    registry = get_session_registry()
    added: list[str] = []

    def _register(session_id: str = "sess_context", **attrs):
        state = attrs.pop("state", SimpleNamespace())
        values = {
            "alive": True,
            "daemon": SimpleNamespace(state=state),
            "profile": SimpleNamespace(provider="anthropic"),
            "acp_usage": {},
        }
        values.update(attrs)
        session = SimpleNamespace(**values)
        registry[session_id] = session
        added.append(session_id)
        return session

    yield _register
    for session_id in added:
        registry.pop(session_id, None)


@pytest.mark.asyncio
async def test_context_route_returns_snapshot_fields_from_daemon(
    client, register_session
):
    snapshot = {
        "available": True,
        "current_prompt_tokens": 42_000,
        "current_prompt_tokens_estimated": True,
        "model_context_window_tokens": 200_000,
        "hard_cap_tokens": 180_000,
        "automatic_compaction_threshold_tokens": 150_000,
        "threshold_source": "automatic",
        "compaction_status": "idle",
    }
    state = SimpleNamespace(
        get_context_compaction_snapshot=AsyncMock(return_value=snapshot)
    )
    register_session(state=state)

    response = await client.get("/sessions/sess_context/context")

    assert response.status_code == 200
    assert response.json() == {
        "used": 42_000,
        "window": 200_000,
        "hard_cap": 180_000,
        "threshold": 150_000,
        "threshold_source": "automatic",
        "enabled": None,
        "estimated": True,
        "status": "idle",
        "source": "daemon",
    }
    state.get_context_compaction_snapshot.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_context_route_uses_acp_usage(client, register_session):
    register_session(
        profile=SimpleNamespace(provider="acp"),
        acp_usage={"used": 12_345, "size": 100_000},
    )

    response = await client.get("/sessions/sess_context/context")

    assert response.status_code == 200
    assert response.json() == {
        "used": 12_345,
        "window": 100_000,
        "hard_cap": None,
        "threshold": None,
        "threshold_source": None,
        "enabled": None,
        "estimated": False,
        "status": "available",
        "source": "acp",
    }


@pytest.mark.asyncio
async def test_context_route_returns_conflict_when_daemon_is_not_running(
    client, register_session
):
    register_session(alive=False, daemon=None)

    response = await client.get("/sessions/sess_context/context")

    assert response.status_code == 409
    assert response.json() == {"detail": "Session daemon is not running"}


@pytest.mark.asyncio
async def test_compact_route_returns_existing_rpc_result(client, register_session):
    state = SimpleNamespace(
        compact_command=AsyncMock(return_value="Compaction started")
    )
    register_session(state=state)

    response = await client.post("/sessions/sess_context/compact")

    assert response.status_code == 200
    assert response.json() == {"result": "Compaction started"}
    state.compact_command.assert_awaited_once_with("now")


@pytest.mark.asyncio
async def test_compact_route_returns_conflict_when_daemon_is_not_running(
    client, register_session
):
    register_session(alive=False, daemon=None)

    response = await client.post("/sessions/sess_context/compact")

    assert response.status_code == 409
    assert response.json() == {"detail": "Session daemon is not running"}
