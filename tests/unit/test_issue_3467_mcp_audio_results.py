"""MCP audio stays bounded and reaches only models that accept tool audio."""

import base64
import io
import json
import wave
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from kollabor_ai import message_content
from kollabor_ai.providers.anthropic_provider import AnthropicProvider
from kollabor_ai.providers.models import AnthropicConfig, OpenAIResponsesConfig
from kollabor_ai.providers.openai_responses_provider import OpenAIResponsesProvider
from unit.test_tool_call_contract_golden import FakeNativeToolsHandler, _run_mixed_turn


def silent_wav():
    data = io.BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(8000)
        writer.writeframes(b"\0\0" * 80)
    return base64.b64encode(data.getvalue()).decode("ascii")


@pytest.mark.asyncio
async def test_audio_tool_output_reaches_capable_model_without_leaking_bytes():
    store_type = getattr(message_content, "EphemeralAudioStore", None)
    assert store_type is not None
    store = store_type()
    encoded = silent_wav()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "text", "text": "before"},
        {"type": "audio", "mimeType": "audio/wav", "data": encoded},
        {"type": "text", "text": "after"},
    ]}))
    executor = ToolExecutor(peer, None, audio_store=store)
    result = await executor._execute_mcp_tool({"id": "call_native", "name": "listen"})
    assert result.success and store.count == 1
    assert encoded not in result.output and encoded not in json.dumps(result.to_dict())

    class Handler(FakeNativeToolsHandler):
        async def execute_tool_calls(self, _executor):
            return [result]

    history = await _run_mixed_turn(Handler())
    content = history[1].content
    assert [part["type"] for part in content] == ["text", "audio", "text"]
    assert encoded not in json.dumps(content)
    messages = [{"role": "tool", "tool_call_id": "call_native", "content": content}]

    provider = OpenAIResponsesProvider(OpenAIResponsesConfig(api_key="test", model="gpt-6.3-astra"))
    provider.set_media_resolver(store.resolve)
    output = provider._prepare_request(messages, None, False)["input"][0]["output"]
    assert [part["type"] for part in output] == ["input_text", "input_audio", "input_text"]
    assert output[1]["audio_url"].endswith(encoded)
    provider.last_request_payload = {"output": output}
    assert encoded not in str(provider.last_request_payload)

    other = AnthropicProvider(AnthropicConfig(api_key="test", model="claude-sonnet-4-5"))
    other.set_media_resolver(store.resolve)
    output = other._prepare_request(messages)["messages"][0]["content"][0]["content"]
    assert "audio unavailable" in str(output).lower() and encoded not in str(output)

    store.clear()
    output = provider._prepare_request(messages, None, False)["input"][0]["output"]
    assert "audio unavailable" in str(output).lower()


@pytest.mark.asyncio
async def test_malformed_unsupported_and_failed_audio_are_not_stored():
    store_type = getattr(message_content, "EphemeralAudioStore", None)
    assert store_type is not None
    store = store_type()
    encoded = silent_wav()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "audio", "mimeType": "audio/wav", "data": "not-base64"},
        {"type": "audio", "mimeType": "audio/mpeg", "data": encoded},
    ]}))
    executor = ToolExecutor(peer, None, audio_store=store)
    result = await executor._execute_mcp_tool({"id": "a", "name": "listen"})
    assert result.success and store.count == 0
    assert encoded not in result.output and "not-base64" not in result.output
    peer.call_mcp_tool.return_value = {"isError": True, "content": [
        {"type": "audio", "mimeType": "audio/wav", "data": encoded}
    ]}
    failed = await executor._execute_mcp_tool({"id": "b", "name": "listen"})
    assert not failed.success and store.count == 0 and encoded not in failed.error
