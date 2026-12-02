from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.message_content import EphemeralImageStore, normalize_message_content
from kollabor_ai.providers.errors import ProviderError


def _service(tmp_path, model):
    config = MagicMock()
    config.get = lambda key, default=None: {
        "kollabor.llm.enable_streaming": False,
        "kollabor.llm.use_explicit_tool_accumulation": False,
        "kollabor.llm.max_retries": 0,
    }.get(key, default)
    profile = MagicMock()
    profile.provider = "openai"
    profile.name = "vision-rejection-test"
    profile.get_model.return_value = model
    profile.get_temperature.return_value = 0.7
    profile.get_max_tokens.return_value = 4096
    profile.get_timeout.return_value = 30

    service = APICommunicationService(config, tmp_path, profile)
    provider = MagicMock()
    provider.provider_name = "openai"
    provider.model = model
    provider.supports_vision = True
    provider.call = AsyncMock()
    service._provider = provider
    service._initialized = True
    return service, provider


def _image_message():
    store = EphemeralImageStore()
    content = normalize_message_content(
        [{"type": "image", "image": "data:image/png;base64,iVBORw0KGgo="}],
        store,
    )
    return [{"role": "user", "content": content}]


@pytest.mark.asyncio
async def test_unsupported_image_response_becomes_actionable_error(tmp_path):
    model = "new-provider-vision-model-2026-11"
    service, provider = _service(tmp_path, model)
    provider.call.side_effect = ProviderError(
        f"model {model} does not support image input",
        provider="openai",
        error_code="invalid_request",
    )

    with pytest.raises(ProviderError) as raised:
        await service.call_llm(_image_message())

    assert raised.value.error_code == "vision_not_supported"
    assert "choose a model that supports images" in raised.value.safe_message.lower()
    provider.call.assert_awaited_once()


@pytest.mark.asyncio
async def test_unrelated_provider_error_is_not_reclassified_as_vision_rejection(tmp_path):
    service, provider = _service(tmp_path, "new-provider-vision-model-2026-11")
    provider.call.side_effect = ProviderError(
        "Unsupported parameter: temperature",
        provider="openai",
        error_code="invalid_request",
    )

    with pytest.raises(ProviderError) as raised:
        await service.call_llm(_image_message())

    assert raised.value.error_code == "invalid_request"
