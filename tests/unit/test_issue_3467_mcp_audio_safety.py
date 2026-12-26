"""MCP audio limits, dispatch boundaries, and unsupported model behavior."""

import base64
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.native_tools_handler import NativeToolsHandler
from kollabor_agent.tool_executor import ToolExecutionResult, ToolExecutor
from kollabor_ai.message_content import EphemeralAudioStore, MessageContentError
from kollabor_ai.providers.gemini_provider import GeminiProvider
from kollabor_ai.providers.models import OpenAIResponsesConfig
from kollabor_ai.providers.openai_responses_provider import OpenAIResponsesProvider
from unit.test_issue_3467_mcp_audio_results import silent_wav
from unit.test_tool_call_contract_golden import FakeNativeToolsHandler, _run_mixed_turn


def test_invalid_and_overlong_wav_are_rejected_without_retaining_bytes():
    store = EphemeralAudioStore()
    data_size = 8000 * 2 * 1200 + 2
    header = (b"RIFF" + struct.pack("<I", data_size + 36) + b"WAVEfmt "
              + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
              + b"data" + struct.pack("<I", data_size) + b"\0\0")
    for value in (base64.b64encode(header).decode(), base64.b64encode(b"not a wav").decode(), "bad@"):
        with pytest.raises(MessageContentError):
            store.add_base64(value, "audio/wav")
    assert store.count == 0


@pytest.mark.asyncio
async def test_audio_count_limits_are_bounded():
    store = EphemeralAudioStore()
    peer = SimpleNamespace(call_mcp_tool=AsyncMock(return_value={"content": [
        {"type": "audio", "mimeType": "audio/wav", "data": silent_wav()} for _ in range(17)
    ]}))
    executor = ToolExecutor(peer, None, audio_store=store)
    for index in range(4):
        result = await executor._execute_mcp_tool({"id": str(index), "name": "listen"})
        parts = result.metadata["mcp_model_content"]
        assert sum(part["type"] == "audio" for part in parts) == 16
        assert "audio unavailable" in parts[-1]["text"]
    assert store.count == 64
    result = await executor._execute_mcp_tool({"id": "last", "name": "listen"})
    assert store.count == 64 and not result.metadata.get("mcp_model_content")


@pytest.mark.asyncio
async def test_audio_is_retained_for_native_dispatch_only():
    peer = SimpleNamespace(
        tool_registry={"fixture_listen": {"server": "fixture", "remote_name": "listen", "enabled": True}},
        call_mcp_tool=AsyncMock(return_value={"content": [
            {"type": "audio", "mimeType": "audio/wav", "data": silent_wav()}
        ]}),
    )
    bus = SimpleNamespace(emit_with_hooks=AsyncMock(return_value={}), get_service=lambda _: None)
    store = EphemeralAudioStore()
    executor = ToolExecutor(peer, bus, audio_store=store)
    xml = await executor.execute_tool({"id": "xml", "type": "mcp_tool", "name": "fixture_listen"})
    assert xml.success and store.count == 0 and "not available" in xml.output
    api = SimpleNamespace(get_last_tool_calls=lambda: [SimpleNamespace(id="native", name="fixture_listen", input={})])
    config = SimpleNamespace(get=lambda _key, default=None: default)
    result = (await NativeToolsHandler(peer, None, api, config).execute_tool_calls(executor))[0]
    assert result.success and store.count == 1
    assert result.metadata["mcp_model_content"][0]["type"] == "audio"


@pytest.mark.asyncio
async def test_budget_does_not_restore_spilled_audio_result_text():
    audio = {"type": "audio", "source": {"kind": "managed_upload", "media_id": "aud_fixture"}}
    result = ToolExecutionResult(
        tool_id="call_native", tool_type="mcp_tool", success=True, output="bounded preview",
        metadata={"mcp_model_content": [{"type": "text", "text": "X" * 100_000}, audio],
                  "mcp_model_text_digest": "digest-of-unbounded-output"},
    )

    class Handler(FakeNativeToolsHandler):
        async def execute_tool_calls(self, _executor):
            return [result]

    history = await _run_mixed_turn(Handler())
    assert history[1].content == [{"type": "text", "text": "bounded preview"}, audio]


def test_other_models_get_an_explicit_audio_unavailable_notice():
    content = [{"type": "audio", "source": {"kind": "managed_upload", "media_id": "aud_fixture"}}]
    messages = [{"role": "tool", "tool_call_id": "call", "content": content}]
    provider = OpenAIResponsesProvider(OpenAIResponsesConfig(api_key="test", model="gpt-5.4"))
    wire = provider._prepare_request(messages, None, False)["input"][0]["output"]
    assert "audio unavailable" in str(wire).lower()
    assert "audio unavailable" in GeminiProvider._function_response(messages[0], {})["text"].lower()
