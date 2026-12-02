"""Regression coverage for the assistant-stream transport contract (#1532)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from assistant_stream.serialization.assistant_transport import AssistantTransportResponse
from kollabor_engine.routes import messages


@pytest.mark.asyncio
async def test_protocol_chunks_encode_as_assistant_transport_frames() -> None:
    async def source():
        yield SimpleNamespace(type="text-delta", text_delta="reply")

    stream = messages._assistant_protocol_stream(source(), {"completed": False})
    response = AssistantTransportResponse(stream)
    body = [
        item.decode() if isinstance(item, bytes) else item
        async for item in response.body_iterator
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
    assert frames[1] == {"type": "text-delta", "path": [0], "textDelta": "reply"}
