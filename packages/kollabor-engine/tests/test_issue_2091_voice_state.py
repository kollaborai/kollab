from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app, get_session_registry


@pytest.mark.asyncio
async def test_voice_state_uses_only_system_snapshot():
    state = SimpleNamespace(
        get_voice_state=AsyncMock(return_value={"voice_requested": True, "voice_activity": {"stage": "listening"}}),
        get_hub_state=AsyncMock(),
        get_active_profile=AsyncMock(),
        get_context_compaction_snapshot=AsyncMock(),
    )
    registry = get_session_registry()
    registry["voice-test"] = SimpleNamespace(state=state)
    try:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
            response = await client.get("/sessions/voice-test/voice-state")
        assert response.status_code == 200
        assert response.json() == {"voice_requested": True, "voice_activity": {"stage": "listening"}}
        state.get_voice_state.assert_awaited_once()
        state.get_hub_state.assert_not_awaited()
        state.get_active_profile.assert_not_awaited()
        state.get_context_compaction_snapshot.assert_not_awaited()
    finally:
        registry.pop("voice-test", None)
