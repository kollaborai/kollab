"""Tool display handles missing output and error text (#2041)."""

from kollabor_agent.tool_executor import ToolExecutionResult
from kollabor_tui.tool_display import format_tool_output, get_tool_result_summary


def test_malformed_file_operation_with_none_output_formats_as_empty():
    result = ToolExecutionResult("call_1", "malformed_file_op", True, output=None)

    assert format_tool_output(result) == []


def test_file_edit_with_none_output_formats_diff():
    result = ToolExecutionResult(
        "call_1", "file_edit", True, output=None, metadata={"diff_info": {}}
    )

    assert format_tool_output(result)[0] == "    "


def test_failed_tool_with_none_error_gets_summary():
    result = ToolExecutionResult("call_1", "terminal", False, error=None)

    assert get_tool_result_summary(result) == "Error: "
