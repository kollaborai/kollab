"""Regression coverage for the assistant route's path-addressed wire chunks."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import messages


@pytest.mark.asyncio
async def test_protocol_stream_maps_sdk_deltas_to_assistant_wire_parts() -> None:
    async def source():
        yield SimpleNamespace(type="reasoning-delta", reasoning_delta="thinking")
        yield SimpleNamespace(type="text-delta", text_delta="reply")

    chunks = [
        chunk
        async for chunk in messages._assistant_protocol_stream(
            source(), {"completed": False}
        )
    ]

    assert [chunk.type for chunk in chunks] == [
        "part-start",
        "text-delta",
        "part-finish",
        "part-start",
        "text-delta",
        "part-finish",
    ]
    assert chunks[0].part == {"type": "reasoning"}
    assert chunks[1].path == [0]
    assert chunks[1].text_delta == "thinking"
    assert chunks[3].part == {"type": "text"}
    assert chunks[4].path == [1]
    assert chunks[4].text_delta == "reply"
