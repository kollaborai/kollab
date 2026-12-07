"""#2251: a tool scope never blocks goal_report, the goal system's own control channel."""

import unittest
from unittest.mock import AsyncMock, MagicMock

from kollabor_agent.tool_executor import ToolExecutor, ToolExecutionResult

from kollabor.goals.tooling import register_goal_tools


def _executor() -> ToolExecutor:
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value=None)
    return ToolExecutor(mcp_integration=MagicMock(), event_bus=bus, terminal_timeout=10, mcp_timeout=20)


def _result(tool_type: str) -> ToolExecutionResult:
    return ToolExecutionResult(tool_id="t", tool_type=tool_type, success=True, output="handled")


class GoalReportScopeTests(unittest.IsolatedAsyncioTestCase):
    async def _goal_report_reaches_handler(self, executor: ToolExecutor) -> None:
        handler = AsyncMock(return_value=_result("goal_report"))
        executor.register_plugin_handler("goal_report", handler, bypass_scope=True)
        result = await executor.execute_tool({"type": "goal_report", "id": "goal_report_0"})
        handler.assert_awaited_once()
        self.assertTrue(result.success, result.error)

    async def test_bundle_scope_does_not_block_goal_report(self):
        executor = _executor()
        executor.set_bundle_scope(["file-read", "terminal"])
        await self._goal_report_reaches_handler(executor)

    async def test_run_scope_does_not_block_goal_report(self):
        executor = _executor()
        executor.set_run_tool_scope(["file-read"])
        await self._goal_report_reaches_handler(executor)

    async def test_other_plugin_handlers_keep_their_scope_check(self):
        executor = _executor()
        executor.set_bundle_scope(["file-read"])
        handler = AsyncMock(return_value=_result("vault_write"))
        executor.register_plugin_handler("vault_write", handler)
        result = await executor.execute_tool({"type": "vault_write", "id": "v1"})
        handler.assert_not_awaited()
        self.assertFalse(result.success)

    def test_goal_tooling_registers_goal_report_past_scopes(self):
        executor = MagicMock()
        register_goal_tools(MagicMock(), executor, MagicMock())
        args, kwargs = executor.register_plugin_handler.call_args
        self.assertEqual(args[0], "goal_report")
        self.assertIs(kwargs.get("bypass_scope"), True)


if __name__ == "__main__":
    unittest.main()
