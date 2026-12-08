"""An ACP harness saves and finishes hub tasks through kollab-hub MCP (#2322).

Runs the real `kollabor.mcp_hub` stdio server against a real hub socket, the
path a Claude Code or Codex harness takes.
"""

import pytest

from plugins.hub.supervisor import SupervisorState
from plugins.hub.task_ledger import TaskLedger
from tests.integration.test_acp_hub_collaboration import peers  # noqa: F401


@pytest.mark.asyncio
async def test_task_tools_checkpoint_and_complete_a_card(peers, tmp_path):  # noqa: F811
    sapphire = await peers("sapphire")
    ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    sapphire.hub._task_ledger = ledger
    sapphire.hub._supervisor_state = SupervisorState()
    card = ledger.create(
        assigner="koordinator",
        assignee="sapphire",
        directive="check the PR",
        card_id="acp-2322",
    )
    sapphire.hub._supervisor_state.nudges[card.id] = 1.0

    saved = await sapphire.call(
        "task_checkpoint", {"task_id": card.id, "note": "CI is queued"}
    )

    assert saved["success"] is True
    assert ledger.get(card.id).last_checkpoint_note() == "CI is queued"
    assert card.id not in sapphire.hub._supervisor_state.nudges

    done = await sapphire.call(
        "task_complete", {"task_id": card.id, "result": "PR is ready"}
    )

    assert done["success"] is True
    finished = ledger.get(card.id)
    assert finished.status == "qa_review"
    assert finished.result == "PR is ready"


@pytest.mark.asyncio
async def test_task_tools_report_an_unknown_card(peers, tmp_path):  # noqa: F811
    sapphire = await peers("sapphire")
    sapphire.hub._task_ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))

    saved = await sapphire.call(
        "task_checkpoint", {"task_id": "no-such-card", "note": "progress"}
    )

    assert saved["success"] is False
    assert "no-such-card" in saved["error"]
