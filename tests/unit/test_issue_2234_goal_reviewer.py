"""Reviewer contract for goal completion (#2234)."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.goals.reviewer import load_reviewer_prompt, resolve_reviewer_profile, review_goal


@pytest.mark.asyncio
@pytest.mark.parametrize(("text", "verdict"), [
    ("MET.\nproof", "met"), ("not met!\nmissing", "not_met"),
    ("Impossible:\nblocked", "impossible"), ("maybe", "error"),
])
async def test_provider_verdict(monkeypatch, text, verdict):
    from kollabor_ai.providers import registry
    call = AsyncMock(return_value=SimpleNamespace(get_text_content=lambda: text))
    monkeypatch.setattr(registry, "create_config_from_profile", lambda data: data)
    monkeypatch.setattr(registry.ProviderRegistry, "get_provider", AsyncMock(return_value=SimpleNamespace(call=call)))
    result = await review_goal("objective", "x" * 60001 + "end", [{"ref": "proof"}], "custom", {"model": "m"})
    assert result.verdict == verdict
    assert call.await_args.kwargs["messages"][0]["content"] == "custom"
    assert "end" in call.await_args.kwargs["messages"][1]["content"]
    assert "x" * 60001 not in call.await_args.kwargs["messages"][1]["content"]


def test_prompt_and_profile():
    default = load_reviewer_prompt({})
    assert "You are the goal reviewer" in default
    assert load_reviewer_prompt({"goals.reviewer_prompt": "custom"}) == "custom"
    active = SimpleNamespace(to_dict=lambda: {"model": "active"})
    selected = SimpleNamespace(to_dict=lambda: {"model": "selected"})
    manager = SimpleNamespace(get_active_profile=lambda: active, get_profile=lambda name: selected if name == "other" else None)
    assert resolve_reviewer_profile({}, manager)["model"] == "active"
    assert resolve_reviewer_profile({"goals.reviewer_profile": "other"}, manager)["model"] == "selected"
    assert resolve_reviewer_profile({"goals.reviewer_profile": "missing"}, manager)["model"] == "active"
