"""One send stays one Gallery entry if the system clock moves backward."""

import json
from types import SimpleNamespace

import pytest
from kollabor_engine import server
from kollabor_engine.routes import media as routes


@pytest.mark.asyncio
async def test_upload_before_queue_timestamp_still_lists_one_send(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace" / "conversations"
    media_dir = workspace / "media" / "conversation"
    media_dir.mkdir(parents=True)
    (media_dir / "index.json").write_text(
        json.dumps(
            [
                {
                    "ref": "20261203-120000-abcd",
                    "ts": 20,
                    "sha256": "same",
                    "queue_request_id": "req",
                },
                {
                    "ref": "20261203-120001-abcd",
                    "ts": 10,
                    "sha256": "same",
                    "managed_upload_id": "img_1",
                },
            ]
        )
    )
    session = SimpleNamespace(
        conversation_id="conversation",
        _disk_conversation_dir=lambda: workspace,
    )
    monkeypatch.setattr(server, "get_session_registry", lambda: {"session": session})
    monkeypatch.setattr(routes, "_conversations_dir", lambda: tmp_path / "engine")

    listing = await routes.list_media("session")

    assert [entry["ref"] for entry in listing["media"]] == ["20261203-120000-abcd"]
