"""Malformed WAV chunks must not turn a successful tool result into a failure."""

import base64
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from kollabor_ai.message_content import EphemeralAudioStore


@pytest.mark.asyncio
async def test_broken_chunk_length_is_an_unavailable_audio_block():
    data = b"RIFF" + struct.pack("<I", 12) + b"WAVEJUNK" + struct.pack("<I", 0xffffffff)
    encoded = base64.b64encode(data).decode()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "text", "text": "The report is ready."},
        {"type": "audio", "mimeType": "audio/wav", "data": encoded},
    ]}))
    store = EphemeralAudioStore()
    result = await ToolExecutor(peer, None, audio_store=store)._execute_mcp_tool({"id": "a", "name": "listen"})
    assert result.success and "The report is ready." in result.output
    assert "not available" in result.output and encoded not in result.output
    assert store.count == 0
