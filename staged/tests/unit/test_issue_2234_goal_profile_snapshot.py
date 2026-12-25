"""Goal completion reviews keep the profile selected when the goal was created (#2234)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


def _profile(name):
    return SimpleNamespace(name=name, to_dict=lambda: {"name": name, "model": name})


@pytest.mark.asyncio
async def test_pending_review_uses_profile_name_captured_for_goal(
    monkeypatch, tmp_path
):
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
        pending_completion={"control": {"evidence": []}},
    )

    profiles = {"profile-A": _profile("profile-A"), "profile-B": _profile("profile-B")}
    active_profile = ["profile-A"]
    manager = SimpleNamespace(
        get_active_profile=lambda: profiles[active_profile[0]],
        get_profile=lambda name: profiles.get(name),
    )
    coord = SimpleNamespace(
        config={},
        profile_manager=manager,
        conversation_history=[],
        response_parser=SimpleNamespace(
            register_plugin_tag=lambda *args, **kwargs: None
        ),
        tool_executor=SimpleNamespace(
            register_plugin_handler=lambda *args, **kwargs: None
        ),
    )
    review = AsyncMock(return_value=ReviewResult("met", [], "profile-A"))
    monkeypatch.setattr("kollabor.goals.driver.review_goal", review)

    # Model a persisted goal profile while keeping this test red on the current
    # schema, which does not yet have a goal_profile_name column.
    original_get = store.get

    def get_with_profile_name(goal_id):
        record = original_get(goal_id)
        record.goal_profile_name = "profile-A"
        return record

    monkeypatch.setattr(store, "get", get_with_profile_name)
    active_profile[0] = "profile-B"

    await GoalTurnDriver(service, coord)._review_pending_completion(goal.goal_id)

    assert review.await_args.args[4] == profiles["profile-A"].to_dict()
    store.close()


def test_goal_creation_persists_the_active_profile_name(tmp_path, monkeypatch):
    from kollabor.commands.system_commands.handlers.goal import GoalCommandHandler
    from kollabor.goals.service import GoalService
    from kollabor.state.goal_store import GoalStore

    store = GoalStore(tmp_path / "goals.db")
    service = GoalService(store, daemon_id="test")
    profile = _profile("profile-A")
    manager = SimpleNamespace(get_active_profile=lambda: profile)
    event_bus = SimpleNamespace(
        get_service=lambda name: {"profile_manager": manager}.get(name)
    )
    handler = GoalCommandHandler(None, event_bus)
    handler._service = service
    handler._parse_objective = lambda remainder: ({}, "objective", None)
    handler._create_limits = lambda options: (None, 0, 0)
    handler._conversation_uid = lambda: "conversation"
    handler._execution_unavailable_reason = lambda: None
    handler._project_root = lambda: "/repo"
    handler._session_id = lambda: None
    handler._schedule_goal_turn = lambda record: None

    result = handler._do_create("objective")

    assert result.success
    record = store.get_active("conversation")
    assert getattr(record, "goal_profile_name", None) == "profile-A"
    store.close()
