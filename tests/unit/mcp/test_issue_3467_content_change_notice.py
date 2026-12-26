"""Resource and prompt list changes invalidate a server's content revision."""

import pytest
from mcp.types import PromptListChangedNotification, ResourceListChangedNotification

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
@pytest.mark.parametrize("notice", [ResourceListChangedNotification, PromptListChangedNotification])
async def test_legacy_content_change_advances_revision(notice):
    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2025-11-25"
    before = notifier.content_revision
    await notifier._mcp_message_handler(notice())
    assert notifier.content_revision != before
