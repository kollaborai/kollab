"""ACP task tools only mutate cards assigned to their bound worker (#2322)."""

import pytest

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.acp_tools import ACPHubTools
from plugins.hub.plugin import HubPlugin
from plugins.hub.task_ledger import TaskLedger


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("task_checkpoint", {"note": "spoofed progress"}),
        ("task_complete", {"result": "spoofed completion"}),
    ],
)
async def test_acp_task_tool_cannot_mutate_another_workers_card(
    tmp_path, tool, arguments
):
    hub = HubPlugin(event_bus=None)
    hub._identity = AgentRuntime(name="sapphire", identity="sapphire")
    hub._task_ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    card = hub._task_ledger.create(
        assigner="koordinator",
        assignee="other-worker",
        directive="private task",
        card_id="other-task",
    )

    result = await ACPHubTools(hub).call(
        tool, {"task_id": card.id, **arguments}
    )

    assert result["success"] is False
    unchanged = hub._task_ledger.get(card.id)
    assert unchanged.status == "assigned"
    assert unchanged.last_checkpoint_note() == ""


@pytest.mark.asyncio
async def test_acp_task_tools_still_mutate_the_callers_card(tmp_path):
    hub = HubPlugin(event_bus=None)
    hub._identity = AgentRuntime(name="sapphire", identity="sapphire")
    hub._task_ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    card = hub._task_ledger.create(
        assigner="koordinator",
        assignee="sapphire",
        directive="my task",
        card_id="my-task",
    )
    tools = ACPHubTools(hub)

    saved = await tools.call(
        "task_checkpoint", {"task_id": card.id, "note": "progress"}
    )
    done = await tools.call(
        "task_complete", {"task_id": card.id, "result": "ready"}
    )

    assert saved["success"] is True
    assert done["success"] is True
    finished = hub._task_ledger.get(card.id)
    assert finished.last_checkpoint_note() == "progress"
    assert finished.status == "qa_review"
    assert finished.result == "ready"
