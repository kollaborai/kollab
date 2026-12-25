"""Check the schemas offered to a native model for a room invitation (#3310)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.native_tools_handler import NativeToolsHandler
from kollabor_agent.tool_executor import ToolExecutionResult, ToolExecutor

from .llm import test_queue_processor as queue_tests
from .test_agent_dock_rooms import FIRST


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.delenv("KOLLAB_PLUGIN_RUN_TOOLS", raising=False)
    case = queue_tests.TestQueueProcessor()
    case.setUp()
    try:
        role = SimpleNamespace(tools=["file-read"])
        manager = SimpleNamespace(get_active_agent=lambda: role)
        with patch.object(MCPIntegration, "_load_mcp_config"):
            mcp = MCPIntegration(agent_manager=manager, workspace=tmp_path)
        profile = SimpleNamespace(name="sample", get_supports_tools=lambda: True)
        handler = NativeToolsHandler(
            mcp, SimpleNamespace(get_active_profile=lambda: profile), case.api_service, {}
        )
        case.processor._native_tools_handler = handler

        def request(*ids):
            case.loop.run_until_complete(handler.load_tools())
            case.processor.active_request_ids = ids
            case.loop.run_until_complete(
                case.processor._execute_llm_turn_inner(
                    user_message_provided=True, current_parent_uuid="parent"
                )
            )
            return case.streaming_handler.call_llm.call_args.kwargs

        yield role, handler, request, case
    finally:
        case.tearDown()


def names(tools):
    return [tool["name"] for tool in tools or ()]


def test_bundled_roles_gain_only_the_room_schema_for_a_peer_invitation(queue):
    role, handler, _, case = queue
    processor = case.processor
    roles = Path(__file__).resolve().parents[2] / "bundles" / "agents"
    configs = sorted(roles.glob("*/agent.json"))
    assert configs
    for path in configs:
        role.tools = json.loads(path.read_text(encoding="utf-8")).get("tools")
        case.loop.run_until_complete(handler.load_tools())
        before = names(handler.tools)
        processor.active_request_ids = (FIRST + "-reply-2",)
        invited = names(processor._native_tools_for_turn())
        assert invited.count("room_reply") == 1, path
        assert set(invited) == set(before) | {"room_reply"}, path
        processor.active_request_ids = ()
        assert names(processor._native_tools_for_turn()) == before


@pytest.mark.parametrize("invitation", [FIRST, FIRST + "-reply-1"])
def test_offer_room_reply_only_to_the_invited_turn(queue, invitation):
    _, handler, request, _ = queue
    sent = request(invitation)
    assert names(sent["native_tools"]) == ["file_read", "room_reply"]
    assert set(sent["native_tools"][-1]["parameters"]["required"]) == {"message", "invitation"}

    # Discovery can replace the list before the provider reads it.
    handler.tools = [{"name": "fresh_tool"}]
    assert names(sent["native_tools_provider"]()) == ["fresh_tool", "room_reply"]
    assert names(handler.tools) == ["fresh_tool"]
    for ids in [(), ("web-solo",), (FIRST, "another"), (FIRST + "-reply-0",)]:
        direct = request(*ids)
        assert names(direct["native_tools"]) == ["file_read"]
        assert names(direct["native_tools_provider"]()) == ["file_read"]


def test_room_tool_is_unique_even_with_an_empty_or_unrestricted_role(queue):
    role, _, request, _ = queue
    role.tools = ["*"]
    assert names(request(FIRST)["native_tools"]).count("room_reply") == 1
    role.tools = []
    assert names(request(FIRST)["native_tools"]) == ["room_reply"]
    assert not request("web-solo")["native_tools"]


def test_room_does_not_override_tool_controls(queue, monkeypatch):
    _, handler, request, case = queue
    handler.mcp_integration.set_run_tool_scope(["file-read"])
    assert names(request(FIRST)["native_tools"]) == ["file_read"]
    handler.mcp_integration.set_run_tool_scope(None)
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_TOOLS", '["file-read"]')
    assert names(request(FIRST)["native_tools"]) == ["file_read"]
    monkeypatch.delenv("KOLLAB_PLUGIN_RUN_TOOLS")
    handler.tool_calling_enabled = False
    assert request(FIRST)["native_tools_provider"]() is None
    handler.tool_calling_enabled = True
    profile = handler.profile_manager.get_active_profile()
    profile.get_supports_tools = lambda: False
    assert request(FIRST)["native_tools_provider"]() is None
    profile.get_supports_tools = lambda: True
    case.event_bus.emit_with_hooks.return_value = {"main": {"final_data": {"withhold_tools": True}}}
    withheld = request(FIRST)
    assert withheld["native_tools"] is None
    assert withheld["native_tools_provider"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["cli", "plugin"])
async def test_room_handler_cannot_override_an_explicit_run_limit(monkeypatch, limit):
    monkeypatch.delenv("KOLLAB_PLUGIN_RUN_TOOLS", raising=False)
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    executor = ToolExecutor(mcp_integration=None, event_bus=bus)
    executor.set_bundle_scope(["file-read"])
    handler = AsyncMock(
        return_value=ToolExecutionResult(
            tool_id="post", tool_type="room_reply", success=True, output="posted"
        )
    )
    executor.register_plugin_handler("room_reply", handler, bypass_scope=True)
    post = {"type": "room_reply", "id": "post", "invitation": FIRST, "message": "hello"}

    def restrict(tools):
        if limit == "cli":
            executor.set_run_tool_scope(tools)
        else:
            monkeypatch.setenv("KOLLAB_PLUGIN_RUN_TOOLS", json.dumps(tools))

    restrict(["file-read"])
    result = await executor.execute_tool(dict(post))
    assert not result.success
    handler.assert_not_awaited()
    restrict(["room-reply"])
    assert (await executor.execute_tool(dict(post))).success
    handler.assert_awaited_once()


def test_room_reply_xml_uses_named_attributes_and_body(queue):
    from kollabor.llm.llm_coordinator import LLMService
    from kollabor_agent.tool_definition import ToolDefinition, ToolParameter
    from kollabor_agent.tool_registry import ToolRegistry
    from kollabor_ai.response_parser import ResponseParser

    tool = ToolDefinition(
        name="room-reply",
        description="Reply to an invited room.",
        category="test",
        xml_tag="room_reply",
        xml_form="mixed",
        xml_attributes=["invitation"],
        xml_body_param="message",
        parameters=[
            ToolParameter("invitation", "string", "Room invitation", required=True),
            ToolParameter("message", "string", "Reply text", required=True),
        ],
    )
    registry = ToolRegistry()
    registry.register(tool, replace=True)
    coordinator = LLMService.__new__(LLMService)
    coordinator.response_parser = ResponseParser()

    with patch(
        "kollabor_agent.tool_registry.get_registry", return_value=registry
    ):
        coordinator._register_registry_tool_tags()

    parsed = coordinator.response_parser.parse_response(
        '<room_reply invitation="web-room-1">hi</room_reply>'
    )
    room_calls = parsed["components"]["plugin_tools"]
    assert len(room_calls) == 1
    assert room_calls[0]["invitation"] == "web-room-1"
    assert room_calls[0]["message"] == "hi"

@pytest.mark.asyncio
async def test_invited_room_reply_bypasses_role_scope_only(monkeypatch):
    from kollabor.llm.llm_coordinator import LLMService

    monkeypatch.delenv("KOLLAB_PLUGIN_RUN_TOOLS", raising=False)
    handler = AsyncMock(
        return_value=ToolExecutionResult(
            tool_id="post", tool_type="room_reply", success=True, output="posted"
        )
    )
    config = SimpleNamespace(get=lambda key, default=None: default)
    stub = SimpleNamespace(
        agent_manager=None,
        config=config,
        conversation_manager=MagicMock(),
        cancel_processing=False,
        _observe_tool_operation=MagicMock(),
        _refresh_native_tools_after_scope_change=MagicMock(),
        _room_reply=handler,
        _speak=None,
    )
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    LLMService._init_tools_and_parsers(stub, config, bus, MagicMock())
    executor = stub.tool_executor
    executor.set_bundle_scope(["file-read"])
    post = {"type": "room_reply", "id": "post", "invitation": FIRST, "message": "hello"}

    result = await executor.execute_tool(dict(post))
    assert result.success
    handler.assert_awaited_once()

    executor.set_run_tool_scope(["file-read"])
    denied = await executor.execute_tool(dict(post))
    assert not denied.success
    handler.assert_awaited_once()
