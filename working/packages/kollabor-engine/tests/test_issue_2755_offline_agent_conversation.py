"""Offline Web UI agents retain the conversation they reopen."""

from __future__ import annotations

from fastapi import FastAPI
from kollabor_engine.handover import HandoverStore
from kollabor_engine.routes import sessions
from starlette.requests import Request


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

    restarted = HandoverStore(7433, path=tmp_path / "handover.json")
    restarted.acquire()
    assert restarted.last_conversation("lapis", str(tmp_path)) == "saved-conversation"
    restarted.close()


def test_create_session_request_can_resume_the_offline_agent_conversation():
    request = sessions.CreateSessionRequest(
        identity="lapis",
        workspace="/workspace",
        resume_conversation_id="saved-conversation",
    )

    assert request.resume_conversation_id == "saved-conversation"


def test_offline_agent_row_carries_its_saved_conversation(tmp_path, monkeypatch):
    class Store:
        def last_conversation(self, identity, workspace):
            assert identity == "lapis"
            assert workspace == str(tmp_path)
            return "saved-conversation"

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sessions, "_handover_store", Store())
    monkeypatch.setattr(
        "kollabor_engine.routes.agents.ran_in", lambda _folder: {"lapis": 1.0}
    )
    monkeypatch.setattr(
        "kollabor_engine.routes.agents.persona_in", lambda *_: {}
    )

    rows = sessions._offline_agents([], {})

    assert rows[0]["conversation_id"] == "saved-conversation"


async def test_create_session_passes_resume_id_to_daemon_initialization(
    tmp_path, monkeypatch
):
    started = {}
    registry = {}

    class Session:
        def __init__(self, **kwargs):
            self.session_id = kwargs["session_id"]
            self.workspace = kwargs["workspace"]

        async def initialize(self, on_spawned=None, resume_conversation_id=None):
            started["resume_conversation_id"] = resume_conversation_id

        def to_dict(self):
            return {"session_id": self.session_id}

    (tmp_path / "conversations").mkdir()
    (tmp_path / "conversations" / "saved-conversation.jsonl").write_text("{}\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sessions, "EngineSession", Session)
    monkeypatch.setattr(sessions, "apply_persona", lambda *_: None)
    monkeypatch.setattr(sessions, "remember_workspace", lambda *_: None)
    monkeypatch.setattr(
        "kollabor_config.config_utils.get_project_data_dir", lambda *_: tmp_path
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/sessions",
            "headers": [],
            "query_string": b"",
            "app": FastAPI(),
        }
    )

    await sessions.create_session(
        sessions.CreateSessionRequest(
            identity="lapis",
            workspace=str(tmp_path),
            credentials=sessions.Credentials(
                provider="custom",
                api_key="test-key",
                model="test-model",
                base_url="http://127.0.0.1:9/v1",
            ),
            resume_conversation_id="saved-conversation",
        ),
        request,
    )

    assert started["resume_conversation_id"] == "saved-conversation"


async def test_create_session_without_resume_uses_default_initializer_call(
    tmp_path, monkeypatch
):
    started = {}
    registry = {}

    class Session:
        def __init__(self, **kwargs):
            self.session_id = kwargs["session_id"]
            self.workspace = kwargs["workspace"]

        async def initialize(self):
            started["initialized"] = True

        async def shutdown(self):
            pass

        def to_dict(self):
            return {"session_id": self.session_id}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sessions, "_handover_store", None)
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sessions, "EngineSession", Session)
    monkeypatch.setattr(sessions, "apply_persona", lambda *_: None)
    monkeypatch.setattr(sessions, "remember_workspace", lambda *_: None)
    monkeypatch.setattr(
        "kollabor_config.config_utils.get_project_data_dir", lambda *_: tmp_path
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/sessions",
            "headers": [],
            "query_string": b"",
            "app": FastAPI(),
        }
    )

    await sessions.create_session(
        sessions.CreateSessionRequest(
            identity="lapis",
            workspace=str(tmp_path),
            credentials=sessions.Credentials(
                provider="custom",
                api_key="test-key",
                model="test-model",
                base_url="http://127.0.0.1:9/v1",
            ),
        ),
        request,
    )

    assert started["initialized"]
