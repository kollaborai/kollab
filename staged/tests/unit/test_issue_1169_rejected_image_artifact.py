from unittest.mock import AsyncMock, MagicMock

import pytest
from kollabor_engine.media_store import list_for, open_media

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.message_content import EphemeralImageStore, normalize_message_content
from kollabor_ai.providers.errors import ProviderError


@pytest.mark.asyncio
async def test_rejected_image_is_preserved_as_private_session_artifact(tmp_path):
    config = MagicMock()
    config.get = lambda key, default=None: {
        "kollabor.llm.enable_streaming": False,
        "kollabor.llm.use_explicit_tool_accumulation": False,
        "kollabor.llm.max_retries": 0,
    }.get(key, default)
    profile = MagicMock(provider="openai")
    profile.name = "vision-artifact-test"
    profile.get_model.return_value = "unlisted-model"
    profile.get_temperature.return_value = 0.7
    profile.get_max_tokens.return_value = 4096
    profile.get_timeout.return_value = 30
    service = APICommunicationService(config, tmp_path / "raw", profile)
    service.set_session_id("session-one")
    service.set_media_resolver(lambda media_id: "data:image/png;base64,aGVsbG8=")
    provider = MagicMock(
        provider_name="openai", model="unlisted-model", supports_vision=True
    )
    provider.call = AsyncMock(
        side_effect=ProviderError(
            "model does not support image input",
            provider="openai",
            error_code="invalid_request",
        )
    )
    service._provider = provider
    service._initialized = True
    store = EphemeralImageStore()
    content = normalize_message_content(
        [{"type": "image", "image": "data:image/png;base64,aGVsbG8="}], store
    )

    with pytest.raises(ProviderError, match="Choose a model"):
        await service.call_llm([{"role": "user", "content": content}])

    artifacts = list_for(tmp_path, "session-one")
    assert len(artifacts) == 1
    payload, mime = open_media(tmp_path, artifacts[0]["ref"], session_id="session-one")
    assert payload == b"hello"
    assert mime == "image/png"
