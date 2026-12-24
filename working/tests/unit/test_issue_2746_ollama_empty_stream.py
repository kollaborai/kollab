"""Regression coverage for empty streaming replies from local endpoints."""

import asyncio
import json

import pytest

from kollabor_ai.providers.custom_provider import CustomConfig, CustomProvider
from kollabor_ai.providers.errors import EmptyResponseError
from kollabor_ai.providers.models import ProviderType


class _Response:
    status = 200
    headers = {}

    def __init__(self, lines):
        self.content = _Content(lines)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class _Content:
    def __init__(self, lines):
        self.lines = lines

    def __aiter__(self):
        async def generate():
            for line in self.lines:
                yield line

        return generate()


class _Session:
    def __init__(self, lines):
        self.response = _Response(lines)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def post(self, *_args, **_kwargs):
        return self.response


def _line(data):
    return f"data: {json.dumps(data)}\n".encode()


def _provider():
    return CustomProvider(
        CustomConfig(
            provider=ProviderType.CUSTOM,
            api_key="ollama",
            model="qwen2.5:3b",
            base_url="http://127.0.0.1:11434/v1",
        )
    )


def test_empty_ollama_compatible_stream_raises_actionable_error(monkeypatch):
    lines = [
        _line({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
        b"data: [DONE]\n",
    ]
    monkeypatch.setattr(
        "kollabor_ai.providers.custom_provider.aiohttp.ClientSession",
        lambda: _Session(lines),
    )

    async def collect():
        return [
            response
            async for response in _provider().stream([{"role": "user", "content": "hi"}])
        ]

    with pytest.raises(EmptyResponseError, match="OLLAMA_CONTEXT_LENGTH"):
        asyncio.run(collect())
