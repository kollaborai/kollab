from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine import media_store, server
from kollabor_engine.server import create_app


@pytest.mark.asyncio
async def test_legacy_media_refs_are_resolved_with_the_requesting_session(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)
    monkeypatch.setattr(
        "kollabor_engine.routes.media._conversations_dir",
        lambda: tmp_path / "engine",
    )
    sessions = {}
    ref = "20261203-120000-abcd"
    expected = {"one": bytes([1, 2, 3]), "two": bytes([4, 5, 6])}

    for session_id, data_url in (
        ("one", "data:image/png;base64,AQID"),
        ("two", "data:image/png;base64,BAUG"),
    ):
        conversations = tmp_path / session_id / "conversations"
        record = media_store.save(conversations, session_id, data_url)
        media_dir = conversations / "media" / session_id
        (media_dir / f"{record.ref}.png").rename(media_dir / f"{ref}.png")
        index = media_dir / "index.json"
        entries = media_store._read_index(conversations, session_id)
        entries[0]["ref"] = ref
        index.write_text(media_store.json.dumps(entries))
        sessions[session_id] = SimpleNamespace(
            conversation_id=session_id,
            _disk_conversation_dir=lambda path=conversations: path,
        )

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        for session_id, payload in expected.items():
            response = await client.get(
                f"/media/{ref}", params={"session_id": session_id}
            )
            assert response.status_code == 200
            assert response.content == payload

        ambiguous = await client.get(f"/media/{ref}")

    assert ambiguous.status_code == 409
