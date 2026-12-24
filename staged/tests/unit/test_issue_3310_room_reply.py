"""Room replies and registry tags retain their arguments and scope."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor_ai.response_parser import ResponseParser
from kollabor_config import ConfigService
from kollabor_tui.turn_context import current_turn


def enrolled_parser():
    parser = ResponseParser()
    LLMService._register_registry_tool_tags(SimpleNamespace(response_parser=parser))
    return parser


def parse_one(parser, text):
    tools = parser.get_all_tools(parser.parse_response(text))
    assert len(tools) == 1
    return tools[0]


@pytest.mark.asyncio
async def test_scoped_room_reply_reaches_room(tmp_path):
    config = ConfigService(tmp_path / "config.json", None, fast_mode=True)
    stream = MagicMock()
    stream.post_to_room.return_value = {"result": "posted"}
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    bus.get_service.return_value = stream
    stub = SimpleNamespace(
        config=config, agent_manager=None, conversation_manager=MagicMock(),
        _observe_tool_operation=MagicMock(), _refresh_native_tools_after_scope_change=MagicMock(),
        cancel_processing=False, event_bus=bus,
    )
    stub._room_reply = lambda data: LLMService._room_reply(stub, data)
    LLMService._init_tools_and_parsers(stub, config, bus, MagicMock())
    stub.tool_executor.set_bundle_scope(["file-read"])
    token = current_turn.set({"request_ids": ["request-1"]})
    try:
        result = await stub.tool_executor.execute_tool(
            {"type": "room_reply", "invitation": "web-room-1", "message": "hi"}
        )
    finally:
        current_turn.reset(token)
    assert result.success, result.error
    stream.post_to_room.assert_called_once_with("request-1", "web-room-1", "hi")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('<room_reply invitation="web-room-1">hi</room_reply>',
         {"invitation": "web-room-1", "message": "hi"}),
        ("<room_reply invitation='web-room-1'>  你好  </room_reply>",
         {"invitation": "web-room-1", "message": "你好"}),
        ('<hub_msg wait="true" to="jade">hello</hub_msg>',
         {"to": "jade", "wait": "true", "message": "hello"}),
        ('<task_complete id="abc">done</task_complete>',
         {"task_id": "abc", "summary": "done"}),
        ('<hub_claim id="abc" />', {"claim_id": "abc"}),
        ('<hub_claim />', {}),
    ],
)
def test_registry_tags_deliver_named_arguments(text, expected):
    tool = parse_one(enrolled_parser(), text)
    assert {key: tool[key] for key in expected} == expected
