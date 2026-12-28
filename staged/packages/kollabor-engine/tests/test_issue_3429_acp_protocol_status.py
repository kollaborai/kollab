"""Issue #3429: expose the active ACP handshake in session state."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.session import EngineSession  # type: ignore[import-not-found]


@pytest.mark.asyncio
async def test_acp_session_protocol_is_available_in_session_state(monkeypatch):
    session = EngineSession(
        session_id="session_protocol",
        profile=SimpleNamespace(name="harness", model="model", provider="acp"),
    )
    events = asyncio.Queue()
    monkeypatch.setattr(session, "subscribe", lambda: events)
    monkeypatch.setattr(session, "unsubscribe", lambda queue: None)
    tracker = asyncio.create_task(session._track_events())
    try:
        await asyncio.sleep(0)
        events.put_nowait({"type": "acp_session", "protocol": "ACP protocol: v2"})
        await asyncio.sleep(0)
        assert session.to_dict().get("protocol") == "ACP protocol: v2"
    finally:
        tracker.cancel()
        await asyncio.gather(tracker, return_exceptions=True)
