"""A config hook's denial must reach the tool result."""

import json
import shlex
from unittest.mock import MagicMock

import pytest

from kollabor.config_hooks import ConfigHookLoader
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_events import EventBus
from kollabor_events.models import EventType, Hook, HookPriority


async def register_permission(bus, decision, *, cancel=False):
    async def permission(data, event):
        event.cancelled = cancel
        return {"data": {"permission_decision": decision}}

    await bus.register_hook(Hook(
        name="permission", plugin_name="test", event_type=EventType.TOOL_CALL_PRE,
        priority=HookPriority.SECURITY.value, callback=permission,
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("echo 'no writes on Friday' >&2; exit 2", "no writes on Friday"),
        ("exit 2", "Blocked by config hook"),
        ("echo 'écriture interdite' >&2; exit 2", "écriture interdite"),
    ],
)
async def test_config_hook_reason_overrides_prior_approval(tmp_path, monkeypatch, command, reason):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [
        {"hooks": [{"type": "command", "command": "sh -c " + shlex.quote(command)}]}
    ]}}))
    monkeypatch.setattr("kollabor.config_hooks.get_local_config_directory", lambda: tmp_path / "absent")
    monkeypatch.setattr("kollabor.config_hooks.get_config_directory", lambda: config_dir)
    bus = EventBus()
    await register_permission(bus, {"allowed": True, "reason": "Trust all mode enabled"})
    assert await ConfigHookLoader(bus, MagicMock()).load_and_register() == 1
    executor = ToolExecutor(MagicMock(), bus, workspace=tmp_path)

    for _ in range(2):
        result = await executor.execute_tool({"type": "terminal", "id": "test", "command": "true"})
        assert not result.success
        assert result.error == reason


@pytest.mark.asyncio
@pytest.mark.parametrize("needs_yes", [False, True])
async def test_permission_denial_without_config_block(tmp_path, needs_yes):
    bus = EventBus()
    await register_permission(
        bus, {"allowed": False, "reason": "permission refused", "needs_yes": needs_yes}, cancel=True
    )
    executor = ToolExecutor(MagicMock(), bus, workspace=tmp_path)
    executor._ask_for_yes = MagicMock(return_value="approval required")

    result = await executor.execute_tool({"type": "terminal", "id": "test", "command": "true"})
    assert not result.success
    assert result.error == ("approval required" if needs_yes else "permission refused")
