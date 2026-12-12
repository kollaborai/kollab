"""Offline Web UI agents retain the conversation they reopen."""

from __future__ import annotations

from kollabor_engine.handover import HandoverStore
from kollabor_engine.routes.sessions import CreateSessionRequest


def test_dead_webui_session_remains_available_as_offline_agent_history(
    tmp_path, monkeypatch
):
    store = HandoverStore(7433, path=tmp_path / "handover.json")
    store.acquire()
    store._data["sessions"] = [
        {
            "identity": "lapis",
            "workspace": str(tmp_path),
            "conversation_id": "saved-conversation",
            "daemon_pid": 123,
            "daemon_started_at": 1.0,
            "session_id": "web-session",
            "created_at": 2.0,
        }
    ]
    monkeypatch.setattr("kollabor_engine.handover.process_matches", lambda *_: False)

    assert store.prune_dead_sessions() == 1
    assert store.last_conversation("lapis", str(tmp_path)) == "saved-conversation"
    store.close()


def test_create_session_request_can_resume_the_offline_agent_conversation():
    request = CreateSessionRequest(
        identity="lapis",
        workspace="/workspace",
        resume_conversation_id="saved-conversation",
    )

    assert request.resume_conversation_id == "saved-conversation"
