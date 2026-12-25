"""Behavioral regressions discovered by the issue 2814 mutation sweep."""

import asyncio
import json
from dataclasses import FrozenInstanceError

import pytest

import kollabor_events.executor as executor_module
from kollabor.llm.permissions.attach_bridge import AttachPermissionBridge
from kollabor_config.loader import ConfigLoader
from kollabor_events.executor import HookExecutor
from kollabor_events.models import Event, Hook
from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_events.registry import HookRegistry
from plugins.hub.delivery import DeliveryPolicy, SenderContext


def test_successful_hook_marks_attempt_as_successful():
    async def callback(_data, _event):
        return "finished"

    hook = Hook(
        name="success",
        plugin_name="mutation-test",
        event_type="test.event",
        priority=1,
        callback=callback,
        timeout=1,
        retry_attempts=0,
    )
    event = Event(type="test.event", data={}, source="test")

    result = asyncio.run(HookExecutor().execute_hook(hook, event))

    assert result["success"] is True
    assert result["attempts"][0]["success"] is True


def test_stop_policy_cancels_event_after_timeout(monkeypatch):
    async def never_finishes(_data, _event):
        await asyncio.Event().wait()

    async def timeout_without_waiting(awaitable, *, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(executor_module.asyncio, "wait_for", timeout_without_waiting)
    hook = Hook(
        name="timeout",
        plugin_name="mutation-test",
        event_type="test.event",
        priority=1,
        callback=never_finishes,
        timeout=1,
        retry_attempts=0,
        error_action="stop",
    )
    event = Event(type="test.event", data={}, source="test")

    asyncio.run(HookExecutor().execute_hook(hook, event))

    assert event.cancelled is True


def test_unknown_hook_status_is_rejected():
    assert HookRegistry().update_hook_status("missing.hook", "completed") is False


def test_coordinator_delivery_can_wake_the_receiver():
    decision = DeliveryPolicy().decide_sender(
        SenderContext(
            sender="coordinator",
            is_self=False,
            is_coordinator=True,
            is_remote=False,
            approval_state="unknown",
            same_project=False,
        )
    )

    assert decision.mode == "deliver"
    assert decision.wake_allowed is True


def test_non_dict_permission_reply_is_reported_as_failure():
    class NonDictReply:
        def get(self, _key, default=None):
            return True if default is None else default

    class RpcClient:
        async def call(self, _method, _params, timeout=None):
            return NonDictReply()

    class LayoutManager:
        async def show_permission_prompt(self, _details):
            return ConfirmationResponse.APPROVE_ONCE

    failures = []
    asyncio.run(
        AttachPermissionBridge().handle_client_event(
            rpc_client=RpcClient(),
            layout_manager=LayoutManager(),
            event={
                "type": "permission_request",
                "details": {"tool_id": "terminal", "permission_id": "owner-1"},
            },
            on_response_failure=failures.append,
        )
    )

    assert len(failures) == 1
    assert "rejected as stale" in failures[0]


def test_default_git_access_is_confined_to_the_workspace():
    defaults = ConfigLoader(config_manager=None, fast_mode=True).get_base_config()

    git_defaults = defaults["kollabor"]["code"]["git"]
    assert git_defaults["allow_outside_workspace"] is False
    assert git_defaults["read_only"] is False


def test_config_save_does_not_persist_the_rendered_base_prompt(tmp_path):
    target = tmp_path / "config.json"
    loader = ConfigLoader(config_manager=None, fast_mode=True)
    config = {
        "kollabor": {
            "llm": {
                "system_prompt": {
                    "base_prompt": "rendered prompt that must be refreshed",
                    "custom_prompt": "user-owned prompt setting",
                }
            }
        }
    }

    assert loader.save_merged_config(config, save_path=target) is True
    saved = json.loads(target.read_text())
    saved_prompt = saved["kollabor"]["llm"]["system_prompt"]
    assert "base_prompt" not in saved_prompt
    assert saved_prompt["custom_prompt"] == "user-owned prompt setting"


def test_strict_delivery_policy_does_not_wake_unknown_local_sender():
    decision = DeliveryPolicy(strict_local_unknown=True).decide_sender(
        SenderContext(
            sender="unknown",
            is_self=False,
            is_coordinator=False,
            is_remote=False,
            approval_state="unknown",
            same_project=False,
        )
    )

    assert decision.mode == "reject"
    assert decision.wake_allowed is False


def test_invalid_hook_retry_setting_emits_actionable_warning(caplog):
    async def callback(_data, _event):
        return "finished"

    hook = Hook(
        name="invalid-retries",
        plugin_name="mutation-test",
        event_type="test.event",
        priority=1,
        callback=callback,
        timeout=1,
        retry_attempts=-1,
    )
    event = Event(type="test.event", data={}, source="test")

    asyncio.run(HookExecutor().execute_hook(hook, event))

    assert any(
        "Invalid retry_attempts" in record.getMessage() for record in caplog.records
    )


def test_force_sender_override_preserves_wake_permission():
    decision = DeliveryPolicy().decide_sender(
        SenderContext(
            sender="authorized-override",
            is_self=False,
            is_coordinator=False,
            is_remote=False,
            approval_state="unknown",
            same_project=False,
            force=True,
        )
    )

    assert decision.mode == "deliver"
    assert decision.wake_allowed is True
    assert decision.trace_level == "warning"


def test_delivery_decision_cannot_be_mutated_after_policy_evaluation():
    decision = DeliveryPolicy().decide_sender(
        SenderContext(
            sender="approved-agent",
            is_self=False,
            is_coordinator=False,
            is_remote=False,
            approval_state="approved",
            same_project=True,
        )
    )

    with pytest.raises(FrozenInstanceError):
        decision.wake_allowed = False


def test_negative_permission_reply_is_rejected_as_stale():
    class RpcClient:
        async def call(self, _method, _params, timeout=None):
            return {"ok": False, "error": "permission was rejected"}

    class LayoutManager:
        async def show_permission_prompt(self, _details):
            return ConfirmationResponse.APPROVE_ONCE

    failures = []
    asyncio.run(
        AttachPermissionBridge().handle_client_event(
            rpc_client=RpcClient(),
            layout_manager=LayoutManager(),
            event={
                "type": "permission_request",
                "details": {"tool_id": "terminal", "permission_id": "owner-1"},
            },
            on_response_failure=failures.append,
        )
    )

    assert len(failures) == 1
    assert "rejected as stale" in failures[0]
