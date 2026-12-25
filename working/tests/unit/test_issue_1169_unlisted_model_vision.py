from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.message_content import EphemeralImageStore, normalize_message_content
from kollabor_ai.model_registry import supports_vision
from kollabor_ai.providers.models import (
    ProviderType,
    TextContent,
    UnifiedResponse,
    UsageInfo,
)


def test_explicit_provider_vision_support_overrides_catalog_denial(
    tmp_path, monkeypatch
):
    import kollabor_ai.api_communication_service as api_service

    config = MagicMock()
    config.get = lambda key, default=None: default
    profile = MagicMock()
    profile.get_provider.return_value = "openai"
    profile.get_model.return_value = "gpt-4"
    service = APICommunicationService(config, tmp_path, profile)
    provider = MagicMock()
    provider.provider_name = "openai"
    provider.model = "gpt-4"
    provider.supports_vision = True
    service._provider = provider

    monkeypatch.setattr(api_service, "may_support_vision", lambda *_args: False)

    assert service.supports_image_input() is True


@pytest.mark.asyncio
async def test_unlisted_model_image_reaches_native_provider_request(tmp_path):
    config = MagicMock()
    config.get = lambda key, default=None: {
        "kollabor.llm.enable_streaming": False,
        "kollabor.llm.use_explicit_tool_accumulation": False,
        "kollabor.llm.max_retries": 0,
    }.get(key, default)

    model = "new-provider-vision-model-2026-11"
    assert supports_vision(model, "openai") is True

    profile = MagicMock()
    profile.provider = "openai"
    profile.name = "unlisted-vision-test"
    profile.get_model.return_value = model
    profile.get_temperature.return_value = 0.7
    profile.get_max_tokens.return_value = 4096
    profile.get_timeout.return_value = 30

    service = APICommunicationService(config, tmp_path, profile)
    provider = MagicMock()
    provider.provider_name = "openai"
    provider.model = model
    provider.supports_vision = supports_vision(model, "openai")
    provider.call = AsyncMock(
        return_value=UnifiedResponse(
            content=[TextContent(text="I can see the image.")],
            usage=UsageInfo(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            model=model,
            provider=ProviderType.OPENAI,
        )
    )
    service._provider = provider
    service._initialized = True

    store = EphemeralImageStore()
    content = normalize_message_content(
        [{"type": "image", "image": "data:image/png;base64,iVBORw0KGgo="}],
        store,
    )

    result = await service.call_llm([{"role": "user", "content": content}])

    assert result == "I can see the image."
    provider.call.assert_awaited_once()


@pytest.mark.asyncio
async def test_unlisted_vendor_prefixed_model_reaches_native_provider_request(
    tmp_path,
):
    config = MagicMock()
    config.get = lambda key, default=None: {
        "kollabor.llm.enable_streaming": False,
        "kollabor.llm.use_explicit_tool_accumulation": False,
        "kollabor.llm.max_retries": 0,
    }.get(key, default)

    model = "new-vendor/new-vision-model-2026-11"
    assert supports_vision(model, "openrouter") is True

    profile = MagicMock()
    profile.provider = "openrouter"
    profile.name = "unlisted-vendor-vision-test"
    profile.get_model.return_value = model
    profile.get_temperature.return_value = 0.7
    profile.get_max_tokens.return_value = 4096
    profile.get_timeout.return_value = 30

    service = APICommunicationService(config, tmp_path, profile)
    provider = MagicMock()
    provider.provider_name = "openrouter"
    provider.model = model
    provider.supports_vision = supports_vision(model, "openrouter")
    provider.call = AsyncMock(
        return_value=UnifiedResponse(
            content=[TextContent(text="I can see the image.")],
            usage=UsageInfo(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            model=model,
            provider=ProviderType.OPENROUTER,
        )
    )
    service._provider = provider
    service._initialized = True

    store = EphemeralImageStore()
    content = normalize_message_content(
        [{"type": "image", "image": "data:image/png;base64,iVBORw0KGgo="}],
        store,
    )

    result = await service.call_llm([{"role": "user", "content": content}])

    assert result == "I can see the image."
    provider.call.assert_awaited_once()
