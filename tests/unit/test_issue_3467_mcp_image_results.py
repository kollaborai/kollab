"""MCP images remain typed through native tool results without exposing bytes."""

import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from kollabor_ai.message_content import EphemeralImageStore
from kollabor_ai.providers.anthropic_provider import AnthropicProvider
from kollabor_ai.providers.models import AnthropicConfig, OpenAIConfig, OpenAIResponsesConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider
from kollabor_ai.providers.openai_responses_provider import OpenAIResponsesProvider
from unit.test_tool_call_contract_golden import FakeNativeToolsHandler, _run_mixed_turn

IMAGE = base64.b64encode(b"synthetic image bytes").decode("ascii")


@pytest.mark.asyncio
async def test_image_result_reaches_provider_without_entering_text_or_logs():
    store = EphemeralImageStore()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "text", "text": "before"},
        {"type": "image", "mimeType": "image/png", "data": IMAGE},
        {"type": "text", "text": "after"},
    ]}))
    executor = ToolExecutor(peer, None, image_store=store)
    result = await executor._execute_mcp_tool({"id": "call_native", "name": "read"})
    assert result.success
    assert IMAGE not in result.output and IMAGE not in json.dumps(result.to_dict())
    assert store.count == 1

    class Handler(FakeNativeToolsHandler):
        async def execute_tool_calls(self, _executor):
            return [result]

    history = await _run_mixed_turn(Handler())
    content = history[1].content
    assert [part["type"] for part in content] == ["text", "image", "text"]
    assert content[0]["text"] == "before" and content[2]["text"] == "after"
    assert IMAGE not in json.dumps(content)

    messages = [{"role": "tool", "tool_call_id": "call_native", "content": content}]
    responses = OpenAIResponsesProvider(OpenAIResponsesConfig(api_key="test", model="gpt-5.4"))
    responses.set_media_resolver(store.resolve)
    wire = responses._prepare_request(messages, None, False)["input"][0]["output"]
    assert [part["type"] for part in wire] == ["input_text", "input_image", "input_text"]
    assert wire[1]["image_url"].endswith(IMAGE)

    anthropic = AnthropicProvider(AnthropicConfig(api_key="test", model="claude-sonnet-4-5"))
    anthropic.set_media_resolver(store.resolve)
    wire = anthropic._prepare_request(messages)["messages"][0]["content"][0]["content"]
    assert [part["type"] for part in wire] == ["text", "image", "text"]
    assert wire[1]["source"]["data"] == IMAGE

    chat = OpenAIProvider(OpenAIConfig(api_key="test", model="gpt-5.4"))
    chat.set_media_resolver(store.resolve)
    wire = chat._prepare_request_params(messages, None, False)["messages"][0]["content"]
    assert IMAGE not in json.dumps(wire)
    assert "image" in str(wire).lower() and "unavailable" in str(wire).lower()

    store.clear()
    wire = responses._prepare_request(messages, None, False)["input"][0]["output"]
    assert "unavailable" in json.dumps(wire).lower()


@pytest.mark.asyncio
async def test_invalid_and_oversized_images_are_reported_without_storing_data():
    store = EphemeralImageStore(max_image_bytes=3, max_total_bytes=3)
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "image", "mimeType": "image/png", "data": "not-base64"},
        {"type": "image", "mimeType": "image/png", "data": IMAGE},
        {"type": "resource", "resource": {"uri": "x:test", "mimeType": "image/png", "blob": IMAGE}},
    ]}))
    result = await ToolExecutor(peer, None, image_store=store)._execute_mcp_tool({"id": "a", "name": "read"})
    assert result.success and store.count == 0
    assert IMAGE not in result.output and "not-base64" not in result.output
    assert "unavailable" in result.output.lower()


@pytest.mark.asyncio
async def test_failed_mcp_result_does_not_retain_image():
    store = EphemeralImageStore()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"isError": True, "content": [
        {"type": "image", "mimeType": "image/png", "data": IMAGE}
    ]}))
    result = await ToolExecutor(peer, None, image_store=store)._execute_mcp_tool({"id": "a", "name": "read"})
    assert not result.success and store.count == 0 and IMAGE not in result.error
