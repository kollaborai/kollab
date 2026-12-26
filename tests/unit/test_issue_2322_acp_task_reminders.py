"""Hub task reminders name what the worker's harness can run (#2322).

A worker on an ACP harness cannot run kollab's XML task tags: its text never
reaches kollab's tag parser. Told to write <task_checkpoint>, it writes the tag
as plain text, nothing is saved, and the reminder fires again. ACP workers are
told the kollab-hub task tools instead; native workers keep the tags.
"""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.acp_bridge import ACPResult
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_agent.runtime import AgentRuntime
from plugins.hub.models import HubMessage, MessageScope
from plugins.hub.plugin import HubPlugin
from plugins.hub.supervisor import evaluate
from plugins.hub.task_ledger import TaskLedger

ACP_TAGS = {"provider": "acp", "harness": "Claude Code over ACP"}
HARNESSES = [pytest.param(ACP_TAGS, True, id="acp"), pytest.param({}, False, id="native")]


def _row(identity, tags=None, coordinator=False):
    return {
        "identity": identity,
        "state": "idle",
        "is_coordinator": coordinator,
        "project": "proj",
        "tags": tags or {},
    }


def _assert_names_runnable_calls(text, task_id, acp):
    if acp:
        assert "<task_" not in text
        assert f'task_checkpoint tool (task_id "{task_id}"' in text
        assert f'task_complete tool (task_id "{task_id}"' in text
    else:
        assert f'<task_checkpoint id="{task_id}">note</task_checkpoint>' in text
        assert f'<task_complete id="{task_id}">result</task_complete>' in text


@pytest.mark.parametrize("tags, acp", HARNESSES)
def test_stall_nudge_names_calls_the_worker_can_run(tmp_path, tags, acp):
    ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    card = ledger.enqueue(assigner="peridot", directive="slow worker")
    ledger.claim(card.id, "sapphire")
    now = time.time()
    ledger._mutate_locked(
        card.id, lambda c: setattr(c, "last_activity_at", now - 1000) or True
    )

    decisions, _ = evaluate(
        ledger,
        [_row("koordinator", coordinator=True), _row("sapphire", tags)],
        now=now,
    )

    [nudge] = [d for d in decisions if d.kind == "nudge_worker"]
    _assert_names_runnable_calls(nudge.text, card.id, acp)


@pytest.mark.asyncio
@pytest.mark.parametrize("tags, acp", HARNESSES)
async def test_task_reminder_names_calls_the_assignee_can_run(tags, acp):
    plugin = HubPlugin(event_bus=MagicMock())
    plugin._presence = MagicMock()
    plugin._presence.discover_agents_async = AsyncMock(
        return_value=[
            AgentRuntime(
                name="coder", identity="sapphire", agent_id="sapphire-id", tags=tags
            )
        ]
    )
    plugin._deliver_to_agent = AsyncMock(return_value=True)
    task = MagicMock(
        id="task-1",
        assignee="sapphire",
        directive="inspect the harness",
        report_to="koordinator",
    )
    reminder = HubMessage(
        action="message",
        from_agent="koordinator-id",
        from_identity="task-cron",
        to="sapphire",
        content=(
            "[task reminder: task-1] inspect the harness\n"
            "report to: koordinator\n"
            'use <task_checkpoint id="task-1">note</task_checkpoint> to save'
            ' progress or <task_complete id="task-1">result</task_complete>'
            " when done."
        ),
        scope=MessageScope.DIRECT.value,
    )

    assert await plugin._deliver_task_cron_reminder(task, reminder)

    sent = plugin._deliver_to_agent.await_args.args[1]
    assert sent.content.startswith("[task reminder: task-1] inspect the harness\n")
    _assert_names_runnable_calls(sent.content, "task-1", acp)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "tool", "payload"),
    [
        (
            '<task_checkpoint id="task-1">progress</task_checkpoint>',
            "task_checkpoint",
            "progress",
        ),
        (
            '<task_complete id="task-1">finished</task_complete>',
            "task_complete",
            "finished",
        ),
    ],
)
async def test_acp_reply_does_not_show_unexecuted_task_markup_in_history(raw, tool, payload):
    llm = SimpleNamespace(conversation_history=[])
    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator.event_bus = SimpleNamespace(get_service=lambda _name: llm)
    orchestrator._turn_parents = {}
    orchestrator._turn_conversations = {}
    orchestrator._observed_turns = {}
    orchestrator._profile_name = ""
    result = ACPResult(
        1,
        "session",
        raw,
        "end_turn",
        ({"kind": "text", "text": raw},),
        {},
        1,
        "request",
        "rpc",
    )

    await orchestrator._record_result(result, (1, 1))

    reply = llm.conversation_history[-1].content
    assert raw not in reply
    assert "not executed" in reply
    assert tool in reply
    assert payload in reply
