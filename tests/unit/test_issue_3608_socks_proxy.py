"""SOCKS proxy support is part of each distribution's dependency contract."""

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from kollabor_ai.providers.anthropic_provider import AnthropicProvider
from kollabor_ai.providers.azure_provider import AzureOpenAIProvider
from kollabor_ai.providers.gemini_provider import GeminiProvider
from kollabor_ai.providers.models import (
    AnthropicConfig,
    AzureOpenAIConfig,
    GeminiConfig,
    OpenAIConfig,
    OpenRouterConfig,
)
from kollabor_ai.providers.openai_provider import OpenAIProvider
from kollabor_ai.providers.openrouter_provider import OpenRouterProvider


@pytest.mark.parametrize(
    "provider,config",
    [
        (OpenAIProvider, OpenAIConfig(api_key="test", model="test")),
        (AnthropicProvider, AnthropicConfig(api_key="test", model="test")),
        (GeminiProvider, GeminiConfig(api_key="test", model="test")),
        (OpenRouterProvider, OpenRouterConfig(api_key="test", model="test")),
        (AzureOpenAIProvider, AzureOpenAIConfig(api_key="a" * 32, model="test", azure_endpoint="https://example.com")),
    ],
)
@pytest.mark.asyncio
async def test_provider_initializes_with_socks_proxy(monkeypatch, provider, config):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    instance = provider(config)
    try:
        await instance.initialize()
        assert instance._client is not None
    finally:
        await instance._cleanup()


@pytest.mark.parametrize(
    "project", ["pyproject.toml", "packages/kollabor-ai/pyproject.toml", "packages/kollabor-engine/pyproject.toml"]
)
def test_distributions_require_httpx_socks(project):
    root = Path(__file__).resolve().parents[2]
    metadata = tomllib.loads((root / project).read_text())
    dependencies = list(metadata["project"]["dependencies"])
    for group in metadata["project"].get("optional-dependencies", {}).values():
        dependencies.extend(group)
    httpx = [Requirement(item) for item in dependencies if Requirement(item).name == "httpx"]
    assert httpx and all("socks" in item.extras for item in httpx)
