"""Regression coverage for the engine's pinned assistant transport serializer."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from assistant_stream.serialization.assistant_transport import AssistantTransportResponse
from kollabor_engine.routes import messages


@pytest.mark.asyncio
async def test_protocol_chunks_encode_to_path_addressed_wire_frames() -> None:
    async def source():
        yield SimpleNamespace(type="text-delta", text_delta="reply")

    response = AssistantTransportResponse(
        messages._assistant_protocol_stream(source(), {"completed": False})
    )
    body = [
        chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
        async for chunk in response.body_iterator
    ]
    frames = [
        json.loads(line.removeprefix("data: "))
        for chunk in body
        for line in chunk.splitlines()
        if line.startswith("data: {")
    ]

    assert [frame["type"] for frame in frames] == [
        "part-start",
        "text-delta",
        "part-finish",
    ]
    assert frames[1] == {
        "type": "text-delta",
        "path": [0],
        "textDelta": "reply",
    }
