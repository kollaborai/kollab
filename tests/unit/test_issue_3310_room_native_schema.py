"""Check the schemas offered to a native model for a room invitation (#3310)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.native_tools_handler import NativeToolsHandler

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
