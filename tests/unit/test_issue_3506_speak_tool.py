"""The speak tool: when it works, what a yes to a spoken question does, and how a line looks (#3506)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.llm.voice_mode import NOT_ON, SAID, VoiceMode
from kollabor.state.chat_stream_rows import bounded_chat_stream_row
from kollabor_agent.tool_registry import get_registry
from kollabor_agent.yes_approval import NEEDS_YES
from kollabor_ai.response_parser import ResponseParser
from plugins.hub.plugin import HubPlugin
from tests.unit.llm import test_yes_approval as approval_rig
from tests.unit.llm.voice_admission_helpers import make_device_voice_context, make_voice_origin_context

NOTES = approval_rig.NOTES
COMMIT = {"type": "terminal", "id": "call-9", "command": "touch other.txt"}


def line(text: str, **extra) -> dict:
    return {"type": "speak", "name": "speak", "id": "say-1", "text": text, **extra}


async def _agent(mode: str = "confirm_all", *, on: bool = True):
    """An executor with the real approvals, the speak tool, and what went to the room."""
    executor, prompt = await approval_rig._executor(mode)
    said: list[str] = []
    service = object.__new__(LLMService)
    service.tool_executor, service.voice_mode = executor, VoiceMode(said.append)
    if on:
        service.voice_mode.turn_on()
    executor.register_plugin_handler("speak", service._speak, bypass_scope=True)
    return service, executor, prompt, said


# -- it only talks: no approval mode and no voice rule stops it ----------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["confirm_all", "default", "auto_approve_edits", "trust_all"])
@pytest.mark.parametrize(
    "context", [None, make_voice_origin_context, make_device_voice_context], ids=["typed", "room", "device"]
)
async def test_talking_never_needs_a_yes(mode, context):
    """It is also how the agent asks for one: a prompt here would lock it out."""
    _, executor, prompt, said = await _agent(mode)
    result = await executor.execute_tool(
        line("Shall I run it?"), execution_context=context() if context else None
    )

    assert result.success and result.output == SAID and said == ["Shall I run it?"]
    prompt.assert_not_awaited()


@pytest.mark.asyncio
async def test_without_a_listener_it_says_so_and_nothing_goes_out():
    _, executor, _, said = await _agent(on=False)
    result = await executor.execute_tool(line("Hello?"))

    assert not result.success and result.error == NOT_ON and said == []


# -- the user's yes to a question the agent asked out loud ----------------------


@pytest.mark.asyncio
async def test_a_yes_answers_what_was_asked_out_loud_while_the_agent_still_works():
    _, executor, _, _ = await _agent()
    room, approvals = make_voice_origin_context("t1"), executor.yes_approvals
    refused = await executor.execute_tool(dict(NOTES), execution_context=room)
    await executor.execute_tool(line("I want to make notes.txt, okay?"), execution_context=room)
    approvals.on_human_input("yes")  # its turn is not over
    again = await executor.execute_tool(
        approval_rig.again(NOTES), execution_context=make_voice_origin_context("t2")
    )

    assert refused.error == NEEDS_YES
    assert again.success


@pytest.mark.asyncio
async def test_a_yes_never_covers_what_was_asked_only_in_writing():
    _, executor, _, _ = await _agent()
    room, approvals = make_voice_origin_context("t1"), executor.yes_approvals
    await executor.execute_tool(dict(NOTES), execution_context=room)
    await executor.execute_tool(line("I want to make notes.txt, okay?"), execution_context=room)
    await executor.execute_tool(dict(COMMIT), execution_context=room)
    approvals.on_reply_done()  # the turn ends with that one only on the screen
    approvals.on_human_input("yes")

    assert approvals.take(approval_rig.again(NOTES))
    assert not approvals.take(approval_rig.again(COMMIT))


@pytest.mark.asyncio
async def test_a_yes_said_over_the_question_answers_nothing():
    _, executor, _, _ = await _agent()
    room, approvals = make_voice_origin_context("t1"), executor.yes_approvals
    await executor.execute_tool(dict(NOTES), execution_context=room)
    await executor.execute_tool(line("I want to make notes.txt, okay?"), execution_context=room)
    approvals.on_human_input("yes", talk_over=True)

    assert not approvals.take(approval_rig.again(NOTES))


# -- "stop" is the Stop button --------------------------------------------------


def _listening(*, working: bool, ask: bool = False):
    said: list[str] = []
    service = SimpleNamespace(
        voice_mode=VoiceMode(said.append),
        is_processing=working,
        tool_executor=SimpleNamespace(
            yes_approvals=MagicMock(has_open_ask=MagicMock(return_value=ask))
        ),
        conversation_manager=SimpleNamespace(current_session_id="chat"),
        cancel_current_request=MagicMock(),
    )
    service.voice_mode.turn_on()
    return service, said


def test_stop_ends_the_running_turn_and_says_so():
    service, said = _listening(working=True)

    assert LLMService._spoken_stop(service, "Okay, stop.", {}) is True
    service.cancel_current_request.assert_called_once_with()
    assert said == ["Okay, stopping."]


@pytest.mark.parametrize(
    ("text", "working", "ask", "origin", "taken"),
    [
        ("stop", False, False, {}, True),  # nothing runs: the line it cut was all there was
        ("stop", False, True, {}, False),  # the agent asked for a yes: this is the no
        ("stop the server", True, False, {}, False),
        ("stop", True, False, {"voice_hidden": True}, False),
    ],
)
def test_what_else_stop_can_mean(text, working, ask, origin, taken):
    service, said = _listening(working=working, ask=ask)

    assert LLMService._spoken_stop(service, text, origin) is taken
    service.cancel_current_request.assert_not_called()
    assert said == []


# -- where the tool shows up, and where not -------------------------------------


@pytest.mark.asyncio
async def test_no_list_of_tools_offers_it_while_nobody_listens():
    from kollabor_engine.routes.agents import list_tools

    from kollabor_agent.mcp_integration import MCPIntegration
    from kollabor_agent.tool_generators.markdown import render_for_bundle

    _, executor, _, _ = await _agent()
    names = [tool["name"] for tool in (await list_tools())["tools"]]
    mcp = object.__new__(MCPIntegration)
    mcp._get_bundle_tool_list = lambda: None
    native = [tool["name"] for tool in mcp._get_registry_tools()]
    found = await executor._execute_tool_search({"id": "1", "query": "speak"})

    assert get_registry().get("speak") is not None
    assert "speak" not in names and "speak" not in native
    assert "speak:" not in found.output and "- speak" not in found.output
    assert "<speak" not in render_for_bundle(["*"])
    assert "hub-msg" in names and "voice-out" in names  # it is the only one left out


def test_a_model_without_native_tools_speaks_with_a_tag():
    service = object.__new__(LLMService)
    service.response_parser = ResponseParser()
    service._register_registry_tool_tags()
    parsed = service.response_parser.parse_response(
        'On it.\n<speak quiet="true">I will be quiet until it is done.</speak>'
    )
    [call] = service.response_parser.get_all_tools(parsed)

    assert call["type"] == "speak" and call["quiet"] == "true"
    assert call["text"] == "I will be quiet until it is done."
    assert parsed["content"].strip() == "On it."


@pytest.mark.asyncio
async def test_an_agent_cli_speaks_through_kollabs_own_tools():
    from kollabor import mcp_hub

    said: list[str] = []
    llm = SimpleNamespace(voice_mode=VoiceMode(said.append))
    services = {"llm_service": llm, "acp_orchestrator": None}
    hub = SimpleNamespace(
        _acp_hub_token="t", _acp_hub_generation=1,
        event_bus=SimpleNamespace(get_service=services.get),
        _acp_tools=MagicMock(side_effect=AssertionError("not a hub tool")),
    )

    async def call(**arguments):
        return await HubPlugin._handle_acp_hub_call(
            hub, token="t", generation=1, name="speak", arguments=arguments
        )

    [tool] = [tool for tool in mcp_hub._tools() if tool.name == "speak"]
    assert "voice mode is on" in tool.description
    assert await call(text="Hi.") == {"error": NOT_ON}
    llm.voice_mode.turn_on()
    assert await call(text="Hi.") == {"result": SAID}
    assert "error" in await call(text=" ")
    assert said == ["Hi."]


# -- the chat shows what was said, not a tool call ------------------------------


def _row(name: str, status: str = "completed", **args) -> dict:
    return {
        "id": "row-1", "kind": "tool", "status": status, "turn_id": "turn-1",
        "parts": [{
            "type": "tool-call", "tool_call_id": "c1", "tool_name": name,
            "args": args, "result": SAID,
        }],
    }


@pytest.mark.parametrize("name", ["speak", "mcp__kollab-hub__speak", "mcp.kollab-hub.speak"])
def test_a_spoken_line_is_a_reply_in_the_chat(name):
    row = _row(name, text="The build is green.", quiet=False)
    sent = bounded_chat_stream_row(row)

    assert sent["kind"] == "reply" and sent["id"] == "row-1" and sent["turn_id"] == "turn-1"
    assert sent["parts"] == [{"type": "text", "text": "The build is green."}]
    assert row["kind"] == "tool"  # the daemon keeps the call as it was


@pytest.mark.parametrize(
    "row",
    [
        _row("speak", "failed", text="Never heard."),
        _row("speak"),  # no text yet, or a broken call
        _row("mcp__other__speak", text="Another server's tool."),
        _row("hub_msg", text="To an agent."),
    ],
)
def test_every_other_call_stays_a_tool_call(row):
    assert bounded_chat_stream_row(row)["kind"] == "tool"
