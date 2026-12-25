"""A native call and its matching XML tag represent one execution."""

import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutionResult
from kollabor_ai.response_parser import ResponseParser
from tests.unit.llm import test_queue_processor as queue_fixtures


@pytest.mark.parametrize(
    ("name", "native_input", "tag", "expected_xml"),
    [
        ("terminal", {"command": "echo hi"}, "<terminal>echo hi</terminal>", 0),
        ("terminal", {"command": "echo hi"}, "<terminal>echo bye</terminal>", 1),
        ("terminal", {"command": "echo hi", "cwd": "elsewhere"}, "<terminal>echo hi</terminal>", 1),
        ("file_read", {"file": "café.txt"}, "<read><file>café.txt</file></read>", 0),
        ("file_read", {"file": "a.txt"}, "<read><file>b.txt</file></read>", 1),
        ("hub_msg", {"to": "peer", "message": "hi"}, '<hub_msg to="peer">hi</hub_msg>', 0),
        ("hub_msg", {"to": "peer", "message": "bye"}, '<hub_msg to="peer">hi</hub_msg>', 1),
    ],
)
def test_native_and_tag_in_one_reply(name, native_input, tag, expected_xml):
    fixture = queue_fixtures.TestQueueProcessor(methodName="runTest")
    fixture.setUp()
    try:
        parser = ResponseParser()
        parser.register_plugin_tag(
            "hub_msg", re.compile(r'<hub_msg to="([^"]+)">(.*?)</hub_msg>'), "hub_msg",
            lambda match: {"target": match[1], "content": match[2], "wait_attr": "", "force_attr": "",
                           "thread_id": "", "reply_to": "", "kind": "", "notify_kind": "",
                           "task_id": "", "worktree": "", "commit": ""},
        )
        fixture.processor.response_parser = parser
        fixture.streaming_handler.call_llm = AsyncMock(return_value="Working.\n" + tag)
        fixture.native_tools_handler.tool_calling_enabled = True
        fixture.native_tools_handler.mcp_integration.tool_registry = {}
        fixture.tool_executor.plugin_handlers = {"hub_msg": MagicMock()}
        fixture.api_service.has_pending_tool_calls.return_value = True
        fixture.api_service.get_last_tool_calls.return_value = [
            SimpleNamespace(id="native-one", name=name, input=native_input)
        ]
        fixture.api_service.format_tool_result.return_value = {"role": "tool", "content": "done"}
        fixture.api_service.get_last_token_usage.return_value = None
        fixture.api_service.get_last_provider_reasoning.return_value = None
        fixture.api_service.last_thinking_content = None
        fixture.api_service.last_stop_reason = ""
        fixture.api_service.model = "test-model"
        fixture.api_service.provider_type = "test"
        fixture.native_tools_handler.execute_tool_calls = AsyncMock(return_value=[
            ToolExecutionResult("native-one", name, True, output="done")
        ])
        fixture.tool_executor.is_cancelled.return_value = False
        fixture.tool_executor.take_executed_count.return_value = 1 + expected_xml
        fixture.tool_executor.format_result_for_conversation.return_value = "done"
        fixture.tool_executor.execute_tool = AsyncMock(return_value=ToolExecutionResult(
            "xml-one", name, True, output="done"
        ))
        fixture.conversation_logger.log_assistant_message = AsyncMock(return_value="assistant-uuid")
        fixture.processor._drain_env_block = MagicMock(return_value=None)
        fixture.processor._emit_llm_response_and_handle = AsyncMock(return_value=("Working.", False, False))
        fixture.loop.run_until_complete(fixture.processor._execute_llm_turn_inner(
            user_message_provided=True, current_parent_uuid="parent-uuid",
        ))
        assert fixture.native_tools_handler.execute_tool_calls.await_count == 1
        assert fixture.tool_executor.execute_tool.await_count == expected_xml
        logged = fixture.conversation_logger.log_assistant_message.call_args.kwargs["tool_calls"]
        assert len(logged) == 1 + expected_xml
        assistant = fixture.add_message_fn.call_args.args[0]
        assert tag not in assistant.metadata.get("display_content", assistant.content)
    finally:
        fixture.tearDown()
