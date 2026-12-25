"""A dynamically available MCP tool still goes through the permission hook."""

from unittest.mock import AsyncMock

import pytest
import test_issue_3467_dynamic_scope as fixture

from kollabor_events.models import EventType


@pytest.mark.asyncio
async def test_dynamically_granted_tool_remains_subject_to_permission(monkeypatch, tmp_path):
    integration, executor, _service = fixture._setup(monkeypatch, tmp_path)
    try:
        await integration.connect_mcp_server('fixture')
        alias = next(iter(integration.tool_registry))
        connection = integration.server_connections['fixture']
        connection.call_tool = AsyncMock()

        async def hook(event, *_args, **_kwargs):
            if event == EventType.TOOL_CALL_PRE:
                return {'cancelled': True, 'main': {'final_data': {'permission_decision': {'reason': 'denied'}}}}
            return {}

        integration.event_bus.emit_with_hooks = AsyncMock(side_effect=hook)
        result = await executor.execute_tool({'type': 'mcp_tool', 'id': 'call', 'name': alias, 'arguments': {}})
        assert not result.success and result.metadata.get('permission_denied')
        connection.call_tool.assert_not_awaited()
    finally:
        await integration.shutdown()
