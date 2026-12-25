"""The goal reviewer survives a custom prompt and a transient provider error (#2234)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.goals.reviewer import VERDICT_FORMAT, review_goal


def _stub(monkeypatch, call):
    from kollabor_ai.providers import registry

    monkeypatch.setattr(registry, "create_config_from_profile", lambda data: data)
    monkeypatch.setattr(
        registry.ProviderRegistry,
        "get_provider",
        AsyncMock(return_value=SimpleNamespace(call=call)),
    )


async def _no_sleep(_seconds):
    return None


@pytest.mark.asyncio
async def test_a_custom_prompt_still_gets_the_verdict_format(monkeypatch):
    call = AsyncMock(return_value=SimpleNamespace(get_text_content=lambda: "MET"))
    _stub(monkeypatch, call)
    await review_goal("o", "t", [], "Be strict.", {"model": "m"}, sleep=_no_sleep)
    system = call.await_args.kwargs["messages"][0]["content"]
    assert system.startswith("Be strict.")
    assert system.rstrip().endswith(VERDICT_FORMAT)


@pytest.mark.asyncio
async def test_a_transient_error_is_retried(monkeypatch):
    ok = SimpleNamespace(get_text_content=lambda: "NOT MET\nno tests")
    call = AsyncMock(side_effect=[RuntimeError("429 rate limited"), ok])
    _stub(monkeypatch, call)
    result = await review_goal("o", "t", [], "p", {"model": "m"}, sleep=_no_sleep)
    assert result.verdict == "not_met"
    assert result.reasons == ["no tests"]
    assert call.await_count == 2


@pytest.mark.asyncio
async def test_errors_after_three_attempts(monkeypatch):
    call = AsyncMock(side_effect=RuntimeError("down"))
    _stub(monkeypatch, call)
    result = await review_goal("o", "t", [], "p", {"model": "m"}, sleep=_no_sleep)
    assert result.verdict == "error"
    assert call.await_count == 3
