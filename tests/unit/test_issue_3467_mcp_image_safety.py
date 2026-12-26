"""Budget and native-dispatch boundaries for MCP image results."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import kollabor_ai.providers.openai_responses_provider as responses_module
from kollabor_agent.native_tools_handler import NativeToolsHandler
from kollabor_agent.tool_executor import ToolExecutionResult, ToolExecutor
from kollabor_ai.message_content import EphemeralImageStore
from kollabor_ai.providers.anthropic_provider import AnthropicProvider
from kollabor_ai.providers.gemini_provider import GeminiProvider
from kollabor_ai.providers.models import AnthropicConfig, OpenAIResponsesConfig
from kollabor_ai.providers.openai_responses_provider import OpenAIResponsesProvider

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
from unit.test_tool_call_contract_golden import FakeNativeToolsHandler, _run_mixed_turn


@pytest.mark.asyncio
async def test_native_dispatch_retains_images_but_xml_dispatch_does_not():
    encoded = PNG
    peer = SimpleNamespace(
        tool_registry={"fixture_screenshot": {"server": "fixture", "remote_name": "screenshot", "enabled": True}},
        call_mcp_tool=AsyncMock(return_value={"content": [
            {"type": "image", "mimeType": "image/png", "data": encoded}
        ]}),
    )
    bus = SimpleNamespace(emit_with_hooks=AsyncMock(return_value={}), get_service=lambda _: None)
    store = EphemeralImageStore()
    executor = ToolExecutor(peer, bus, image_store=store)
    tool = {"id": "xml", "type": "mcp_tool", "name": "fixture_screenshot", "arguments": {}}
    with patch("kollabor_tui.display_tap.publish_semantic") as publish:
        xml = await executor.execute_tool(tool)
        assert xml.success and store.count == 0 and "not available" in xml.output, xml.error

        api = SimpleNamespace(get_last_tool_calls=lambda: [
            SimpleNamespace(id="native", name="fixture_screenshot", input={})
        ])
        config = SimpleNamespace(get=lambda _key, default=None: default)
        native = NativeToolsHandler(peer, None, api, config)
        results = await native.execute_tool_calls(executor)
        assert results[0].success and store.count == 1
        assert results[0].metadata["mcp_model_content"][0]["type"] == "image"
        events = [call.kwargs for call in publish.call_args_list if call.args[1] == "tool_result"]
        assert all("mcp_model_content" not in event["metadata"] for event in events)
        assert encoded not in str(events)


@pytest.mark.asyncio
async def test_spilled_text_is_not_restored_via_image_metadata():
    image = {"type": "image", "source": {"kind": "managed_upload", "media_id": "img_fixture"}}
    result = ToolExecutionResult(
        tool_id="call_native", tool_type="mcp_tool", success=True, output="bounded preview",
        metadata={"mcp_model_content": [{"type": "text", "text": "X" * 100_000}, image],
                  "mcp_model_text_digest": "digest-of-unbounded-output"},
    )

    class Handler(FakeNativeToolsHandler):
        async def execute_tool_calls(self, _executor):
            return [result]

    history = await _run_mixed_turn(Handler())
    assert history[1].content == [{"type": "text", "text": "bounded preview"}, image]


@pytest.mark.asyncio
async def test_result_and_session_image_counts_are_bounded():
    store = EphemeralImageStore()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "image", "mimeType": "image/png", "data": PNG} for _ in range(17)
    ]}))
    executor = ToolExecutor(peer, None, image_store=store)
    for index in range(4):
        result = await executor._execute_mcp_tool({"id": str(index), "name": "image"})
        parts = result.metadata["mcp_model_content"]
        assert sum(p["type"] == "image" for p in parts) == 16
        assert "unavailable" in parts[-1]["text"]
    assert store.count == 64
    result = await executor._execute_mcp_tool({"id": "last", "name": "image"})
    assert store.count == 64 and not result.metadata.get("mcp_model_content")
    assert PNG not in result.output


@pytest.mark.asyncio
async def test_embedded_image_and_structured_content_keep_order():
    store = EphemeralImageStore()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={
        "content": [
            {"type": "text", "text": "before"},
            {"type": "resource", "resource": {"uri": "file:chart", "mimeType": "image/png", "blob": PNG}},
            {"type": "resource", "resource": {"uri": "file:notes", "mimeType": "text/plain", "text": "after"}},
        ],
        "structuredContent": {"count": 1},
    }))
    result = await ToolExecutor(peer, None, image_store=store)._execute_mcp_tool({"id": "a", "name": "tool"})
    parts = result.metadata["mcp_model_content"]
    assert [part["type"] for part in parts] == ["text", "image", "text", "text"]
    assert parts[0]["text"] == "before" and parts[2]["text"] == "after"
    assert '"count": 1' in parts[3]["text"]
    assert store.resolve(parts[1]["source"]["media_id"]).endswith(PNG)
    assert PNG not in result.output and PNG not in str(parts)


def test_provider_fallback_and_multimodal_text_budget(monkeypatch):
    store = EphemeralImageStore()
    media_id = store.add_data_url("data:image/png;base64," + PNG)
    content = [
        {"type": "text", "text": "x" * 100},
        {"type": "image", "source": {"kind": "managed_upload", "media_id": media_id}},
    ]
    messages = [{"role": "tool", "tool_call_id": "call", "content": content}]
    provider = OpenAIResponsesProvider(OpenAIResponsesConfig(api_key="test", model="gpt-5.4"))
    provider.set_media_resolver(store.resolve)
    monkeypatch.setattr(responses_module, "RESPONSES_TOOL_OUTPUT_MAX_CHARS", 30)
    wire = provider._prepare_request(messages, None, False)["input"][0]["output"]
    assert len(wire[0]["text"]) <= 30 and "truncated" in wire[0]["text"]
    assert wire[1]["type"] == "input_image"
    provider._supports_vision = False
    fallback = provider._prepare_request(messages, None, False)["input"][0]["output"]
    assert "unavailable" in fallback.lower() and PNG not in fallback
    assert "unavailable" in GeminiProvider._function_response(messages[0], {})["text"].lower()
    anthropic = AnthropicProvider(AnthropicConfig(api_key="test", model="claude-sonnet-4-5"))
    none_result = anthropic._prepare_request([{"role": "tool", "tool_call_id": "call", "content": None}])
    assert none_result["messages"][0]["content"][0]["content"] == ""
    none_result = provider._prepare_request([{"role": "tool", "tool_call_id": "call", "content": None}], None, False)
    assert none_result["input"][0]["output"] == ""
