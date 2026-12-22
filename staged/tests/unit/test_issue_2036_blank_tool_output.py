"""A tool that returns only blank text must not end the turn (#2036).

Capturing an agent that has just started returns blank lines. The one-line summary drawn
beside the tool took the first line of that text and raised IndexError, which ended the
turn with "list index out of range" and left no traceback in the log.
"""

import pytest

import tests.unit.llm.test_queue_processor as queue_tests
from kollabor_agent.tool_executor import ToolExecutionResult
from kollabor_tui.tool_display import get_result_summary_modern, get_tool_result_summary


@pytest.mark.parametrize("blank", ["\n", " ", "\n\n\n", "\t \n"])
@pytest.mark.parametrize("summary", [get_tool_result_summary, get_result_summary_modern])
def test_a_tool_that_returns_blank_text_gets_a_summary(summary, blank):
    result = ToolExecutionResult(tool_id="call_1", tool_type="hub_capture", success=True, output=blank)
    tool = {"name": "hub_capture", "arguments": {"name": "lapis"}}
    assert isinstance(summary(result, tool), str)


def test_a_failed_turn_logs_the_line_that_raised(caplog):
    case = queue_tests.TestQueueProcessor("test_a_failed_turn_tells_web_clients_why")
    case.setUp()
    try:
        case.streaming_handler.call_llm.side_effect = IndexError("list index out of range")
        with caplog.at_level("ERROR", logger="kollabor_agent.queue_processor"):
            case.loop.run_until_complete(
                case.processor._execute_llm_turn_inner(user_message_provided=True, current_parent_uuid="turn")
            )
    finally:
        case.tearDown()
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "IndexError: list index out of range" in logged
    assert 'queue_processor.py", line ' in logged
