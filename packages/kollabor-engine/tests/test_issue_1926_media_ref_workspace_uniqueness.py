from types import SimpleNamespace

import pytest
from kollabor_engine import media_store, server
from kollabor_engine.routes import media as routes


@pytest.mark.asyncio
async def test_media_refs_from_distinct_workspaces_do_not_alias(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "_conversations_dir", lambda: tmp_path / "engine")
    monkeypatch.setattr(media_store.time, "strftime", lambda *_: "20261203-120000")
    monkeypatch.setattr(media_store.secrets, "token_hex", lambda _: "abcd")
    sessions = {}
    records = {}
    for sid, payload in (("one", "data:image/png;base64,AQID"), ("two", "data:image/png;base64,BAUG")):
        conversations = tmp_path / sid / "conversations"
        records[sid] = media_store.save(conversations, sid, payload)
        sessions[sid] = SimpleNamespace(
            conversation_id=sid,
            _disk_conversation_dir=lambda path=conversations: path,
        )
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)

    assert records["one"].ref != records["two"].ref
    for sid, expected in (("one", bytes([1, 2, 3])), ("two", bytes([4, 5, 6]))):
        listing = await routes.list_media(session_id=sid)
        image = await routes.get_media(listing["media"][0]["ref"])
        assert image.body == expected
