"""What leaves for Azure names the deployment and the API version, wherever the address was typed (#3451)."""

import json

import httpx
import openai
import pytest

from kollabor_ai.providers.azure_provider import AzureOpenAIProvider
from kollabor_ai.providers.registry import create_config_from_profile

RESOURCE = "https://my-resource.openai.azure.com"
PROFILE = {"provider": "azure_openai", "model": "gpt-5.4", "api_key": "a" * 32}
ANSWER = {
    "id": "a",
    "object": "chat.completion",
    "created": 1,
    "model": "gpt-5.4",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


@pytest.fixture
def sent(monkeypatch):
    """The requests that leave the OpenAI client."""
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=ANSWER)

    real = openai.AsyncOpenAI
    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        openai, "AsyncOpenAI", lambda **options: real(**options, http_client=httpx.AsyncClient(transport=transport))
    )
    return requests


@pytest.mark.parametrize(
    ("fields", "deployment", "version"),
    [
        (
            {"azure_endpoint": RESOURCE, "deployment_id": "my-deployment", "api_version": "2025-01-01-preview"},
            "my-deployment",
            "2025-01-01-preview",
        ),
        ({"azure_endpoint": RESOURCE + "/"}, "gpt-5.4", "2024-02-15-preview"),
        # Add Provider and AZURE_OPENAI_ENDPOINT fill in the general address.
        ({"base_url": RESOURCE}, "gpt-5.4", "2024-02-15-preview"),
        ({"base_url": RESOURCE, "azure_endpoint": None, "api_version": None}, "gpt-5.4", "2024-02-15-preview"),
    ],
    ids=["own deployment and version", "defaults", "general address", "empty fields"],
)
@pytest.mark.asyncio
async def test_a_message_goes_to_the_deployment_with_the_api_version(sent, fields, deployment, version):
    provider = AzureOpenAIProvider(create_config_from_profile({**PROFILE, **fields}))
    await provider.initialize()
    await provider.call([{"role": "user", "content": "hello"}])
    await provider.shutdown()

    (request,) = sent
    assert str(request.url) == f"{RESOURCE}/openai/deployments/{deployment}/chat/completions?api-version={version}"
    assert request.headers["api-key"] == PROFILE["api_key"]
    assert json.loads(request.content)["model"] == deployment


def test_an_azure_profile_without_any_address_is_refused():
    with pytest.raises(ValueError, match="azure_endpoint"):
        create_config_from_profile({**PROFILE, "azure_endpoint": None})
