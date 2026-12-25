"""Regression coverage for stopping pipe tool chains at their budget."""

from unittest.mock import AsyncMock, MagicMock

from kollabor_agent.tool_executor import ToolExecutionResult
from tests.unit.llm.test_queue_processor import TestQueueProcessor


def test_pipe_budget_stop_does_not_execute_xml_tools_from_limited_response():
    case = TestQueueProcessor()
    case.setUp()
    try:
        case.renderer.pipe_mode = True
        case.native_tools_handler.tool_calling_enabled = False
        case.api_service.has_pending_tool_calls.return_value = False
        case.api_service.get_last_token_usage.return_value = None
        case.api_service.last_thinking_content = None
        case.api_service.last_stop_reason = ""
        case.tool_executor.is_cancelled.return_value = False
        case.tool_executor.take_executed_count.return_value = 1
        case.tool_executor.format_result_for_conversation.return_value = "ok"
        case.tool_executor.execute_tool = AsyncMock(return_value=ToolExecutionResult(
            tool_id="terminal_1", tool_type="terminal", success=True, output=""
        ))
        case.response_parser.parse_response.return_value = {
            "content": "response at budget", "components": {}, "turn_completed": False,
        }
        case.response_parser.get_all_tools.return_value = [
            {"id": "terminal_1", "type": "terminal", "command": "printf ''"}
        ]
        case.conversation_logger.log_assistant_message = AsyncMock(return_value="uuid")
        case.conversation_logger.log_system_message = AsyncMock()
        case.processor._drain_env_block = MagicMock(return_value=None)
        case.processor._emit_llm_response_and_handle = AsyncMock(
            return_value=("response at budget", False, True)
        )
        # This flag is set by the budget response hook before tool handling.
        case.processor._response_pipe_budget_stop = True

        case.loop.run_until_complete(case.processor._execute_llm_turn_inner(
            user_message_provided=True, current_parent_uuid="parent"
        ))

        case.tool_executor.execute_tool.assert_not_awaited()
    finally:
        case.tearDown()
