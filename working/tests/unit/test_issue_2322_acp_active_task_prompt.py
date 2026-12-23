"""ACP active task context must use calls the harness can run (#2322)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub.plugin import HubPlugin
from plugins.hub.task_ledger import TaskLedger


@pytest.mark.asyncio
async def test_acp_active_task_context_names_checkpoint_and_completion_tools(tmp_path):
    plugin = HubPlugin(event_bus=None)
    plugin._identity = SimpleNamespace(identity="sapphire", tags={"provider": "acp"})
    plugin._task_ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    plugin._task_ledger.create(
        assigner="koordinator",
        assignee="sapphire",
        directive="inspect the change",
        card_id="task-1",
    )
    plugin._refresh_remote_agent_rows = AsyncMock(return_value=[])
    plugin._roster = []
    plugin._change_feed = None
    plugin.config = None
    plugin._relay_agent = None

    prompt = await plugin._hub_live_context()

    assert "task_checkpoint tool (task_id \"task-1\"" in prompt
    assert "task_complete tool (task_id \"task-1\"" in prompt
    assert "<task_checkpoint" not in prompt
    assert "<task_complete" not in prompt
