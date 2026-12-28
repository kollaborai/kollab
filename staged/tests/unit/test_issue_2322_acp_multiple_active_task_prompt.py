"""ACP task instructions must identify every active task (#2322)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub.plugin import HubPlugin
from plugins.hub.task_ledger import TaskLedger


@pytest.mark.asyncio
async def test_acp_active_task_context_names_report_tools_for_each_card(tmp_path):
    plugin = HubPlugin(event_bus=None)
    plugin._identity = SimpleNamespace(identity="sapphire", tags={"provider": "acp"})
    plugin._task_ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    for task_id in ("task-1", "task-2"):
        plugin._task_ledger.create(
            assigner="koordinator", assignee="sapphire", directive=task_id, card_id=task_id
        )
    plugin._refresh_remote_agent_rows = AsyncMock(return_value=[])
    plugin._roster, plugin._change_feed, plugin.config, plugin._relay_agent = [], None, None, None

    prompt = await plugin._hub_live_context()

    for task_id in ("task-1", "task-2"):
        assert f'task_checkpoint tool (task_id "{task_id}"' in prompt
        assert f'task_complete tool (task_id "{task_id}"' in prompt
