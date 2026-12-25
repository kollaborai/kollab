"""Responses remain usable when a server omits token usage."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from kollabor_ai.providers.models import OpenAIConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider
from kollabor_ai.providers.transformers import AnthropicResponseTransformer


@pytest.mark.asyncio
@pytest.mark.parametrize("usage", [{}, {"usage": None}, {"usage": {}}])
async def test_openai_call_without_usage(usage):
    wire_response = {"choices": [{"message": {"content": "Hello, 世界"}}], **usage}
    sdk_response = Mock(model_dump=Mock(return_value=wire_response))
    provider = OpenAIProvider(OpenAIConfig(api_key="test", model="test"))
    provider._initialized = True
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=sdk_response)))
    )

    response = await provider.call([{"role": "user", "content": "Hi"}])

    assert response.get_text_content() == "Hello, 世界"
    assert response.usage.prompt_tokens == response.usage.completion_tokens == 0
    assert not response.usage.prompt_tokens_known
    assert not response.usage.completion_tokens_known


@pytest.mark.asyncio
async def test_openai_call_with_usage():
    wire_response = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 3, "total_tokens": 3},
    }
    provider = OpenAIProvider(OpenAIConfig(api_key="test", model="test"))
    provider._initialized = True
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(
            return_value=Mock(model_dump=Mock(return_value=wire_response))
        )))
    )
    response = await provider.call([{"role": "user", "content": "Hi"}])
    assert response.usage.prompt_tokens == 0
    assert response.usage.completion_tokens == 3
    assert response.usage.prompt_tokens_known and response.usage.completion_tokens_known


@pytest.mark.parametrize("usage", [{}, {"usage": None}, {"usage": {}}])
def test_anthropic_response_without_usage(usage):
    response = AnthropicResponseTransformer.transform_anthropic_response(
        {"content": [{"type": "text", "text": "Hello"}], **usage}, "test"
    )
    assert response.get_text_content() == "Hello"
    assert response.usage.prompt_tokens == response.usage.completion_tokens == 0
    assert not response.usage.prompt_tokens_known
    assert not response.usage.completion_tokens_known


@pytest.mark.parametrize("event", [
    {"type": "message_delta", "usage": None, "delta": {"stop_reason": "end_turn"}},
    {"type": "message_start", "message": {"usage": None}},
])
def test_anthropic_stream_event_with_null_usage(event):
    result = AnthropicResponseTransformer.transform_anthropic_chunk(event, "test")
    if event["type"] == "message_delta":
        assert result.finish_reason == "end_turn"
        assert result.usage is None
    else:
        assert result is None
