"""Malformed goal reviewer verdicts use the bounded retry path (#2234)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_malformed_verdict_is_retried(monkeypatch):
    from kollabor.goals.reviewer import review_goal
    from kollabor_ai.providers import registry

    call = AsyncMock(return_value=SimpleNamespace(get_text_content=lambda: "maybe"))
    monkeypatch.setattr(registry, "create_config_from_profile", lambda data: data)
    monkeypatch.setattr(
        registry.ProviderRegistry,
        "get_provider",
        AsyncMock(return_value=SimpleNamespace(call=call)),
    )

    async def no_sleep(_seconds):
        return None

    result = await review_goal("objective", "transcript", [], "prompt", {"model": "m"}, sleep=no_sleep)
    assert call.await_count == 3
    assert result.verdict == "error"
    assert "invalid reviewer verdict" in result.reasons[0]
