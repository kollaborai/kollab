"""Goal creation and persisted limit behavior for issue 2234."""

from unittest.mock import MagicMock

import pytest

from kollabor.commands.system_commands.handlers.goal import GoalCommandHandler
from kollabor.goals.service import GoalService
from kollabor.state.goal_store import GoalStore


@pytest.fixture
def setup_goal(tmp_path):
    store = GoalStore(tmp_path / "goals.db")
    service = GoalService(store, daemon_id="test")
    yield store, service
    store.close()


def handler_for(service, config=None):
    handler = GoalCommandHandler(None, None, config_manager=config)
    handler._service = service
    handler._conversation_uid = lambda: "conv"
    handler._project_root = lambda: "/repo"
    handler._session_id = lambda: None
    handler._execution_unavailable_reason = lambda: None
    handler._schedule_goal_turn = lambda record: None
    return handler


def test_unlimited_goals_continue_after_40_and_show_no_limit(setup_goal):
    store, service = setup_goal
    goal = service.create_goal("conv", "work", "/repo")
    assert (goal.auto_turn_limit, goal.auto_time_limit_s) == (0, 0)
    store.update_fields(goal.goal_id, goal.record_version, turn_count=41, time_used_seconds=8000)
    goal = store.get(goal.goal_id)
    assert service._bound_stop(goal) is None
    status = handler_for(service)._render_status().message
    assert "turns: 41  " in status
    assert "time: 8000s" in status
    assert "turn 41 |" in service.render_goal_context(goal)


@pytest.mark.parametrize("limit", [40, 80])
def test_stored_turn_limits_still_stop(setup_goal, limit):
    store, service = setup_goal
    goal = service.create_goal("conv", "work", "/repo", auto_turn_limit=limit)
    store.update_fields(goal.goal_id, goal.record_version, turn_count=limit)
    assert "auto_turn_limit" in service._bound_stop(store.get(goal.goal_id))


def test_config_and_create_flags_store_limits(setup_goal):
    store, service = setup_goal
    values = {"goals.auto_turn_limit": 80, "goals.auto_time_limit_s": 12, "goals.token_budget": 250}
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: values.get(key, default)
    handler = handler_for(service, config)
    result = handler._do_create("--time 90m --turns 5 --budget 100 -- work")
    assert result.success, result.message
    goal = store.get(result.data["goal_id"])
    assert (goal.auto_turn_limit, goal.auto_time_limit_s, goal.token_budget) == (5, 5400, 100)


def test_config_defaults_are_saved_and_stop_at_80(setup_goal):
    store, service = setup_goal
    values = {"goals.auto_turn_limit": 80, "goals.auto_time_limit_s": 0, "goals.token_budget": 200}
    config = MagicMock()
    config.get.side_effect = lambda key, default=None: values.get(key, default)
    result = handler_for(service, config)._do_create("work")
    assert result.success, result.message
    goal = store.get(result.data["goal_id"])
    assert (goal.auto_turn_limit, goal.auto_time_limit_s, goal.token_budget) == (80, 0, 200)
    store.update_fields(goal.goal_id, goal.record_version, turn_count=80)
    assert "auto_turn_limit" in service._bound_stop(store.get(goal.goal_id))


def test_help_lists_create_flags():
    registry = MagicMock()
    GoalCommandHandler(registry, None).register_commands()
    definition = registry.register_command.call_args.args[0]
    create = definition.subcommands[0]
    assert all(flag in create.args for flag in ("--budget", "--turns", "--time"))


def test_pause_and_resume_unlimited_goal(setup_goal):
    store, service = setup_goal
    goal = service.create_goal("conv", "work", "/repo")
    service.pause(goal.goal_id)
    result = handler_for(service)._do_resume("--turns 0")
    assert result.success, result.message
    assert store.get(goal.goal_id).auto_turn_limit == 0


def test_resume_unlimited_goal_without_flags_and_with_time_zero(setup_goal):
    store, service = setup_goal
    goal = service.create_goal("conv", "work", "/repo")
    store.update_fields(goal.goal_id, goal.record_version, time_used_seconds=9000)
    service.pause(goal.goal_id)
    assert service.resume(goal.goal_id).status == "active"
    service.pause(goal.goal_id)
    assert service.resume(goal.goal_id, auto_time_limit_s=0).auto_time_limit_s == 0


def test_resume_bounded_goal_still_needs_a_higher_limit(setup_goal):
    store, service = setup_goal
    goal = service.create_goal("conv", "work", "/repo", auto_time_limit_s=60)
    store.update_fields(goal.goal_id, goal.record_version, time_used_seconds=60)
    service.pause(goal.goal_id)
    with pytest.raises(Exception, match="active-time limit reached"):
        service.resume(goal.goal_id)
