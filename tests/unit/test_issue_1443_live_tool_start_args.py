from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutionResult, ToolExecutor
from kollabor_tui.display_tap import DisplayTap


@pytest.mark.asyncio
async def test_native_tool_start_includes_top_level_arguments_but_not_envelope_fields():
    tap = DisplayTap()

    class EventBus:
        def get_service(self, name):
            return tap if name == "display_tap" else None

        async def emit_with_hooks(self, *args, **kwargs):
            return {}

    executor = ToolExecutor(None, EventBus())
    executor._execute_tool_inner = AsyncMock(
        return_value=ToolExecutionResult("native-1", "terminal", True, output="done")
    )
    events = tap.subscribe("test")

    await executor.execute_tool(
        {
            "id": "native-1",
            "type": "terminal",
            "name": "terminal",
            "input": {},
            "command": "echo live",
            "cwd": "/workspace",
            "authorization": "Bearer secret-value",
            "raw": {"provider": "internal"},
            "_execution_context": {"private": True},
        }
    )

    started = next(event for event in iter(events.get_nowait, None) if event["type"] == "tool_start")
    assert started["input"] == {"command": "echo live", "cwd": "/workspace"}
