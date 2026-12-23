"""Regression coverage for native tool names emitted as XML tags."""

import pytest

from kollabor_agent.tool_registry import ToolRegistry
from kollabor_ai.response_parser import ResponseParser

FILE_TOOLS = [
    tool for tool in ToolRegistry.get_global().list_by_category("file_ops") if tool.native_name.startswith("file_")
]


@pytest.mark.parametrize("tool", FILE_TOOLS, ids=lambda tool: tool.native_name)
def test_native_file_tags_match_registered_xml_examples(tool):
    example = tool.examples[0]
    native = example.replace(f"<{tool.xml_tag_name}>", f"<{tool.native_name}>", 1)
    native = native.replace(f"</{tool.xml_tag_name}>", f"</{tool.native_name}>", 1)
    parser = ResponseParser()
    expected = parser.parse_response(example)["components"]["file_operations"]
    actual = parser.parse_response(native)["components"]["file_operations"]
    assert expected
    assert actual == expected


def test_terminal_command_wrapper_and_attributes():
    result = ResponseParser().parse_response('<terminal background="true"><command>printf café</command></terminal>')
    command = result["components"]["terminal_commands"][0]
    assert command["command"] == "printf café"
    assert command["background"] is True


@pytest.mark.parametrize(
    "text",
    [
        '<tool name="hub_msg">example <file_read><file>a</file></file_read></tool>',
        '<functions.hub_msg>{"message":"<file_read><file>a</file></file_read>"}</functions.hub_msg>',
        "<create><file>a</file><content><file_read><file>b</file></file_read></content></create>",
        "`<file_read><file>a</file></file_read>`",
        "@@@FILE dir/a\n<file_read><file>b</file></file_read>\n@@@END",
    ],
)
def test_nested_native_tags_remain_text(text):
    operations = ResponseParser().parse_response(text)["components"]["file_operations"]
    assert all(operation["type"] != "file_read" for operation in operations)


def test_multiple_calls_and_empty_command():
    result = ResponseParser().parse_response(
        "<file_read><file>é.md</file></file_read>"
        "<file_read><file>é.md</file></file_read>"
        "<terminal><command></command></terminal>"
    )
    assert len(result["components"]["file_operations"]) == 2
    assert result["components"]["terminal_commands"] == []
