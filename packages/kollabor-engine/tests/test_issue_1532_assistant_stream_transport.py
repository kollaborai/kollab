"""Regression coverage for the assistant-stream transport contract (#1532)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import messages


@pytest.mark.asyncio
async def test_protocol_chunks_use_python_field_names_for_transport() -> None:
    async def source():
        yield SimpleNamespace(type="text-delta", text_delta="reply")

    chunks = [
        chunk
        async for chunk in messages._assistant_protocol_stream(
            source(),
            {
                "completed": True,
                "usage": {
                    "inputTokens": 2,
                    "outputTokens": 1,
                    "stopReason": "end_turn",
                },
            },
        )
    ]

    text_chunk = next(chunk for chunk in chunks if chunk.type == "text-delta")
    finish_chunk = next(chunk for chunk in chunks if chunk.type == "message-finish")
    assert text_chunk.text_delta == "reply"
    assert finish_chunk.finish_reason == "stop"
