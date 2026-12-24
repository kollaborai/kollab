"""Completion reports and pending reply reminders are scoped to the recipient."""

import asyncio
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.hub.models import HubMessage, MessageScope
from plugins.hub.plugin import HubPlugin, HubWakeDecision
from plugins.hub.task_ledger import TaskLedger


def make_plugin(ledger, identity):
    plugin = HubPlugin.__new__(HubPlugin)
    plugin._task_ledger = ledger
    plugin._identity = MagicMock(identity=identity, agent_id=f"{identity}-id")
    plugin._presence = MagicMock()
    plugin._vault = None
    plugin._handle_stale_task_cron = AsyncMock(return_value=False)
    plugin._decide_hub_wake = lambda *_args, **_kwargs: HubWakeDecision(
        "buffer", False, "busy"
    )
    plugin._seen_messages = OrderedDict()
    plugin._seen_content_hashes = {}
    plugin._pending_hub_wake_ids = OrderedDict()
    plugin._history_lock = asyncio.Lock()
    plugin._display_hub_message = MagicMock()
    plugin._bridge = None
    plugin._change_feed = None
    plugin._route_message = AsyncMock(return_value=[])
    plugin._hub_buffer_retry_queued = False
    llm = SimpleNamespace(
        conversation_history=[], is_processing=True, conversation_logger=None,
        current_parent_uuid=None, queue_agent_hud=MagicMock(),
    )

    class Bus:
        def get_service(self, name):
            return llm if name == "llm_service" else None

        async def emit_with_hooks(self, *args, **kwargs):
            return None

    plugin.event_bus = Bus()
    return plugin, llm


def expect(ledger, task, assignee, requester):
    ledger.expect_reply(
        task_id=task, assignee=assignee, requested_by=requester,
        message_id=f"request-{task}-{requester}-{assignee}", deadline_seconds=120,
    )


def message(identifier, sender, recipient, content, metadata=None):
    return HubMessage(
        action="message", id=identifier, from_agent=f"{sender}-id",
        from_identity=sender, to=recipient, content=content,
        scope=MessageScope.DIRECT.value, metadata=metadata or {},
    )


@pytest.mark.asyncio
async def test_busy_completion_matches_task_sender_and_requester(tmp_path):
    ledger = TaskLedger(str(tmp_path))
    expect(ledger, "task-a", "worker", "lead")
    expect(ledger, "task-b", "worker", "lead")
    expect(ledger, "task-a", "worker", "other")
    expect(ledger, "task-a", "another", "lead")
    plugin, _ = make_plugin(ledger, "lead")

    await plugin._on_message_received(message(
        "ack", "worker", "lead", "OK", {"task_id": "task-a"},
    ))
    assert len(ledger.pending_replies()) == 4
    await plugin._on_message_received(message(
        "report", "worker", "lead", "Tests pass: café ✓",
        {"task_complete": True, "task_id": "task-a"},
    ))
    assert {(r["task_id"], r["assignee"], r["requested_by"])
            for r in ledger.pending_replies()} == {
        ("task-b", "worker", "lead"), ("task-a", "worker", "other"),
        ("task-a", "another", "lead"),
    }
    await plugin._on_message_received(message(
        "report", "worker", "lead", "Tests pass: café ✓",
        {"task_complete": True, "task_id": "task-a"},
    ))
    assert len(ledger.pending_replies()) == 3


@pytest.mark.asyncio
async def test_reminders_only_show_own_requests_and_no_unregistered_tool(tmp_path):
    ledger = TaskLedger(str(tmp_path))
    expect(ledger, "lead-task", "worker", "lead")
    expect(ledger, "other-task", "worker", "other")
    plugin, llm = make_plugin(ledger, "other")
    await plugin._on_message_received(message("note", "worker", "other", "Hello"))
    reminders = [call.kwargs["content"] for call in llm.queue_agent_hud.call_args_list
                 if call.kwargs.get("label") == "pending replies"]
    assert len(reminders) == 1
    assert "other-task" in reminders[0]
    assert "lead-task" not in reminders[0]
    assert "resolve_reply" not in reminders[0]
