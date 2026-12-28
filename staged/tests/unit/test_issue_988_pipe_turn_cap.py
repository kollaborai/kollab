"""Pipe mode stops before executing tools past its model-turn cap (#988)."""

from unittest.mock import AsyncMock, MagicMock

import tests.unit.llm.test_queue_processor as queue_processor_tests
from kollabor_agent.tool_executor import ToolExecutionResult


def test_pipe_turn_cap_displays_last_reply_without_running_its_tool():
    fixture = queue_processor_tests.TestQueueProcessor()
    fixture.setUp()
    try:
        processor = fixture.processor
        processor.pipe_turn_limit = 1
        fixture.renderer.pipe_mode = True
        fixture.native_tools_handler.tool_calling_enabled = False
        fixture.api_service.has_pending_tool_calls.return_value = False
        fixture.api_service.get_last_token_usage = MagicMock(return_value=None)
        fixture.api_service.last_thinking_content = None
        fixture.api_service.last_stop_reason = ""
        fixture.api_service.model = "test-model"
        fixture.api_service.provider_type = "test"
        fixture.tool_executor.is_cancelled.return_value = False
        fixture.tool_executor.execute_tool = AsyncMock(
            return_value=ToolExecutionResult(
                tool_id="terminal_1", tool_type="terminal", success=True, output="ran"
            )
        )
        fixture.response_parser.parse_response.return_value = {
            "content": "The tool request is my last reply.",
            "components": {},
            "turn_completed": False,
        }
        fixture.response_parser.get_all_tools.return_value = [
            {"id": "terminal_1", "type": "terminal", "command": "echo ran"}
        ]
        fixture.conversation_logger.log_assistant_message = AsyncMock(
            return_value="assistant-uuid"
        )
        fixture.conversation_logger.log_system_message = AsyncMock()
        fixture.event_bus.emit_with_hooks = AsyncMock(return_value={})
        processor._drain_env_block = MagicMock(return_value=None)
        processor._emit_llm_response_and_handle = AsyncMock(
            return_value=("The tool request is my last reply.", False, False)
        )

        fixture.loop.run_until_complete(
            processor._execute_llm_turn_inner(
                user_message_provided=True, current_parent_uuid="parent-uuid"
            )
        )

        fixture.message_display_service.display_complete_response.assert_called_once()
        fixture.message_display_service.display_complete_response.assert_called_once_with(
            thinking_duration=fixture.message_display_service.display_complete_response.call_args.kwargs[
                "thinking_duration"
            ],
            response="The tool request is my last reply.",
            tool_results=None,
            thinking_content=[],
        )
        fixture.tool_executor.execute_tool.assert_not_awaited()
        assert processor.pipe_turn_limit_reached is True
    finally:
        fixture.tearDown()
