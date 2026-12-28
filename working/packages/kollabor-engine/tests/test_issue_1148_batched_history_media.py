import pytest
from kollabor_engine import media_store
from kollabor_engine.routes import stream

PNG = "data:image/png;base64,iVBORw0KGgo="


@pytest.mark.asyncio
async def test_batched_history_maps_each_input_media_to_its_stream_row(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(stream, "_conversations_dir", lambda: tmp_path)
    first = media_store.save(tmp_path, "s1", PNG)
    second = media_store.save(tmp_path, "s1", PNG)

    class BatchedSession:
        async def get_history_nonblocking(self):
            return {
                "history": [
                    {
                        "role": "user",
                        "content": "[image1] [image1]",
                        "metadata": {
                            "request_id": "input-1",
                            "request_ids": ["input-1", "input-2"],
                            "chat_stream_inputs": [
                                {"request_id": "input-1", "content": "[image1]"},
                                {"request_id": "input-2", "content": "[image1]"},
                            ],
                        },
                    }
                ]
            }

    rows = [
        {"id": "input-1", "role": "user"},
        {"id": "input-2", "role": "user"},
    ]
    await stream._materialize_history_media(rows, BatchedSession(), "s1")

    assert rows[0]["media"] == [{"ref": first.ref, "mime": "image/png"}]
    assert rows[1]["media"] == [{"ref": second.ref, "mime": "image/png"}]
