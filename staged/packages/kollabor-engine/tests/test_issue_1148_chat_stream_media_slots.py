"""Chat stream history rows retain dense sent-image slots (#1148)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from kollabor_engine import media_store, server
from kollabor_engine.routes import sidebar, stream


def _row() -> dict:
    return {
        "id": "input-1",
        "seq": 1,
        "kind": "input",
        "role": "user",
        "turn_id": None,
        "status": "ended",
        "parts": [
            {"type": "text", "text": "failed [image1], saved [image2]"},
            {"type": "image", "url": "/media/saved-2"},
        ],
        "created_at": "2026-12-11T00:00:00Z",
    }


class _Rpc:
    def __init__(self, snapshot: dict) -> None:
        self.snapshot = snapshot

    async def call(self, method: str, params: dict, *, timeout: float | None = None):
        if method == "state.chat_stream.subscribe":
            return {"events": [self.snapshot]}
        if method == "state.chat_stream.rows":
            return {"rows": [_row()], "older": None}
        raise AssertionError(f"unexpected RPC method: {method}")


class _Session:
    def __init__(self, snapshot: dict) -> None:
        self.rpc = _Rpc(snapshot)
        self.daemon = SimpleNamespace(rpc=self.rpc)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.queue.put_nowait(None)

    def subscribe(self):
        return self.queue

    def unsubscribe(self, queue):
        assert queue is self.queue

    async def get_history_nonblocking(self):
        return {
            "history": [
                {
                    "role": "user",
                    "content": "failed [image1], saved [image2]",
                    "metadata": {"request_id": "input-1"},
                }
            ]
        }


def _install(monkeypatch, tmp_path):
    snapshot = {
        "seq": 2,
        "conversation_uid": "conv-1",
        "generation": "generation-1",
        "type": "snapshot",
        "data": {
            "rows": [_row()],
            "next_seq": 3,
            "older": None,
            "turns": [],
            "inputs": [],
        },
    }
    session = _Session(snapshot)
    registry = {"s1": session}
    monkeypatch.setattr(server, "get_session_registry", lambda: registry)
    monkeypatch.setattr(sidebar, "get_session_registry", lambda: registry)
    monkeypatch.setattr(stream, "get_session_registry", lambda: registry)
    monkeypatch.setattr(stream, "_conversations_dir", lambda: tmp_path, raising=False)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")

    media_store.record_failed(tmp_path, "s1", "image/png")
    saved = media_store.save(tmp_path, "s1", "data:image/png;base64,AQID")
    return TestClient(server.create_app()), saved.ref


def _assert_media_slots(row: dict, saved_ref: str) -> None:
    assert row["media"] == [
        {"ref": "", "mime": "", "failed": True},
        {"ref": saved_ref, "mime": "image/png"},
    ]


def test_stream_snapshot_attaches_history_media_slots(monkeypatch, tmp_path):
    client, saved_ref = _install(monkeypatch, tmp_path)

    response = client.get("/sessions/s1/stream")
    event = next(
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    )

    assert response.status_code == 200
    _assert_media_slots(event["data"]["rows"][0], saved_ref)


def test_older_rows_attach_history_media_slots(monkeypatch, tmp_path):
    client, saved_ref = _install(monkeypatch, tmp_path)

    response = client.get("/sessions/s1/rows")

    assert response.status_code == 200
    _assert_media_slots(response.json()["rows"][0], saved_ref)
