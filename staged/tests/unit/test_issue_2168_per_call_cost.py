"""Estimated token usage must be counted toward an agent's limit."""

from unittest.mock import AsyncMock, MagicMock

from kollabor_ai.cost_calculator import calculate_cost
from tests.unit.llm import test_queue_processor as queue_fixtures


def test_cost_is_counted_before_truncation_continues():
    fixture = queue_fixtures.TestQueueProcessor()
    fixture.setUp()
    try:
        api = fixture.api_service
        api.provider_type = api.effective_provider_type = "openai"
        api.model = api.effective_model = "gpt-4o"
        api.last_call_identity = ("openai", "gpt-4o")
        usage = iter([
            {"prompt_tokens": 1000, "completion_tokens": 500},
            {"prompt_tokens": 1200, "completion_tokens": 100},
        ])

        def get_usage():
            current = next(usage)
            api.last_token_usage_is_estimated = current["prompt_tokens"] == 1000
            return current

        api.get_last_token_usage = MagicMock(side_effect=get_usage)

        async def call_llm(**kwargs):
            if fixture.streaming_handler.call_llm.call_count == 1:
                api.last_stop_reason = "length"
                return "partial"
            assert fixture.session_stats.get("total_estimated_cost_usd", 0) == calculate_cost(
                "openai", "gpt-4o", 1000, 500, 0
            )
            api.last_stop_reason = "stop"
            return "final"

        fixture.streaming_handler.call_llm = AsyncMock(side_effect=call_llm)
        fixture.response_parser.parse_response.return_value = {
            "content": "final", "components": {}, "turn_completed": True,
        }
        fixture.response_parser.get_all_tools.return_value = []
        api.has_pending_tool_calls.return_value = False
        api.get_last_tool_calls.return_value = []
        api.last_thinking_content = None
        fixture.tool_executor.is_cancelled.return_value = False
        fixture.tool_executor.take_executed_count.return_value = 0
        fixture.conversation_logger.log_assistant_message = AsyncMock(return_value="id")
        fixture.processor._drain_env_block = MagicMock(return_value=None)
        fixture.processor._emit_llm_response_and_handle = AsyncMock(
            return_value=("final", False, False)
        )
        fixture.loop.run_until_complete(
            fixture.processor._execute_llm_turn_inner(True, "parent")
        )
        assert fixture.session_stats["total_estimated_cost_usd"] == calculate_cost(
            "openai", "gpt-4o", 1000, 500, 0
        )
        assert fixture.session_stats["total_cost_usd"] == calculate_cost(
            "openai", "gpt-4o", 1200, 100, 0
        )
    finally:
        fixture.tearDown()
