"""Adopted session log validation must not block the engine event loop."""

import asyncio
import threading

import pytest
from kollabor_engine import session as session_module
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_adopt_session_log_validation_keeps_loop_responsive(monkeypatch, tmp_path):
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []
    conversations = tmp_path / "conversations"
    conversations.mkdir()
    session_log = conversations / "conversation.jsonl"
    session_log.write_text("", encoding="utf-8")
    original_is_file = session_module.Path.is_file

    def slow_is_file(path):
        if path == session_log:
            threading.Event().wait(0.08)
            observed.append((canary.is_set(), threading.get_ident() != loop_thread))
        return original_is_file(path)

    class StopAfterValidation:
        async def adopt(self, *_args, **_kwargs):
            raise RuntimeError("stop after log validation")

    monkeypatch.setattr(session_module.Path, "is_file", slow_is_file)
    monkeypatch.setattr(
        EngineSession, "_disk_conversation_dir", lambda _self: str(conversations)
    )
    monkeypatch.setattr(session_module, "get_daemon_pool", lambda: StopAfterValidation())
    loop.call_later(0.01, canary.set)

    with pytest.raises(RuntimeError, match="stop after log validation"):
        await EngineSession.adopt(
            {
                "session_id": "adopted-session",
                "session_log": str(session_log),
            }
        )

    assert observed == [(True, True)], (
        f"adopted session log validation blocked event-loop callbacks: {observed}"
    )
