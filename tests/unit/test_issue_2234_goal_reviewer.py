"""Reviewer contract for goal completion (#2234)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.goals.reviewer import (
    load_reviewer_prompt,
    resolve_reviewer_profile,
    review_goal,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        ("MET.\nproof", "met"),
        ("not met!\nmissing", "not_met"),
        ("Impossible:\nblocked", "impossible"),
        ("maybe", "error"),
    ],
)
async def test_provider_verdict(monkeypatch, text, verdict):
    from kollabor_ai.providers import registry

    call = AsyncMock(return_value=SimpleNamespace(get_text_content=lambda: text))
    monkeypatch.setattr(registry, "create_config_from_profile", lambda data: data)
    monkeypatch.setattr(
        registry.ProviderRegistry,
        "get_provider",
        AsyncMock(return_value=SimpleNamespace(call=call)),
    )
    result = await review_goal(
        "objective", "x" * 60001 + "end", [{"ref": "proof"}], "custom", {"model": "m"}
    )
    assert result.verdict == verdict
    assert call.await_args.kwargs["messages"][0]["content"].startswith("custom\n")
    assert "end" in call.await_args.kwargs["messages"][1]["content"]
    assert "x" * 60001 not in call.await_args.kwargs["messages"][1]["content"]


def test_prompt_and_profile():
    default = load_reviewer_prompt({})
    assert "You are the goal reviewer" in default
    assert load_reviewer_prompt({"goals.reviewer_prompt": "custom"}) == "custom"
    active = SimpleNamespace(to_dict=lambda: {"model": "active"})
    selected = SimpleNamespace(to_dict=lambda: {"model": "selected"})
    manager = SimpleNamespace(
        get_active_profile=lambda: active,
        get_profile=lambda name: selected if name == "other" else None,
    )
    assert resolve_reviewer_profile({}, manager)["model"] == "active"
    assert (
        resolve_reviewer_profile({"goals.reviewer_profile": "other"}, manager)["model"]
        == "selected"
    )
    assert (
        resolve_reviewer_profile({"goals.reviewer_profile": "missing"}, manager)[
            "model"
        ]
        == "active"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("verdict", "status", "event"),
    [
        ("met", "complete", "review_met"),
        ("not_met", "active", "review_rejected"),
        ("impossible", "blocked", "review_impossible"),
        ("error", "complete", "review_skipped"),
        ("disabled", "complete", None),
    ],
)
async def test_pending_review(monkeypatch, tmp_path, verdict, status, event):
    from kollabor.goals.driver import GoalTurnDriver
    from kollabor.goals.reviewer import ReviewResult
    from kollabor.goals.service import GoalService
    from kollabor.state.goal_store import GoalStore

    store = GoalStore(tmp_path / "goals.db")
    service = GoalService(store, daemon_id="test")
    goal = service.create_goal("conversation", "objective", "/repo")
    store.update_fields(
        goal.goal_id,
        goal.record_version,
        pending_completion={"control": {"reason": "done", "evidence": []}},
    )
    coord = SimpleNamespace(
        config={"goals.reviewer_enabled": verdict != "disabled"},
        profile_manager=SimpleNamespace(
            get_active_profile=lambda: SimpleNamespace(
                to_dict=lambda: {"model": "review-model"}
            )
        ),
        conversation_history=[],
        response_parser=SimpleNamespace(register_plugin_tag=lambda *a, **k: None),
        tool_executor=SimpleNamespace(register_plugin_handler=lambda *a, **k: None),
    )
    review = AsyncMock(
        return_value=ReviewResult(
            verdict=verdict, reasons=["missing proof"], model="review-model"
        )
    )
    monkeypatch.setattr("kollabor.goals.driver.review_goal", review)
    await GoalTurnDriver(service, coord)._review_pending_completion(goal.goal_id)
    result = store.get(goal.goal_id)
    assert result.status == status
    assert result.pending_completion is None
    events = store.events(goal.goal_id)
    if event:
        assert any(item.kind == event for item in events)
    if verdict == "not_met":
        assert "reviewer: not met: missing proof" in service.render_goal_context(result)
    if verdict == "disabled":
        review.assert_not_awaited()
    store.close()
