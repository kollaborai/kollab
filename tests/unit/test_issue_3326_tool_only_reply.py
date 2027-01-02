"""A reply that is only a tool call leaves the tool card and no empty reply row (#3326)."""

import httpx
import pytest
from kollabor_engine import server
from kollabor_engine.routes import stream as stream_routes
from kollabor_engine.session import EngineSession

from kollabor.state.chat_stream import ChatStreamService
from kollabor_events.data_models import ConversationMessage
from unit.test_agent_dock_rooms import EXCHANGE, FIRST, Agent, membership
from unit.test_chat_stream_producers import _events, _publish, _State

UID = "conversation-a"


@pytest.fixture
def chat():
    state = _State()
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    _publish(state, "turn_start", turn_id="t", request_id="input")
    return state, stream


def _rows(stream, *kinds):
    rows = stream.subscribe({})["events"][0]["data"]["rows"]
    return [row for row in rows if row["kind"] in kinds]


def _tool_reply(state, *tool_ids, clean="", raw="<read>file</read>"):
    """One model reply that holds tool tags; the tags are taken out of its text."""
    _publish(state, "token", turn_id="t", text=raw)
    _publish(state, "response", turn_id="t", text=clean)
    for tool_id in tool_ids:
        _publish(state, "tool_start", turn_id="t", tool_id=tool_id, tool_name="read")
        _publish(state, "tool_result", turn_id="t", tool_id=tool_id, success=True)


def _complete(state, **fields):
    _publish(state, "turn_complete", turn_id="t", request_id="input", **fields)


@pytest.mark.parametrize("clean", ["", "  \n"])
@pytest.mark.parametrize("tools", [("a",), ("a", "b")])
def test_only_the_cards_and_the_text_after_them_stay(chat, clean, tools):
    state, stream = chat
    _tool_reply(state, *tools, clean=clean)
    _publish(state, "token", turn_id="t", text="Finished")
    _complete(state)

    rows = _rows(stream, "reply", "tool")
    assert [row["kind"] for row in rows] == ["tool"] * len(tools) + ["reply"]
    assert rows[-1]["parts"] == [{"type": "text", "text": "Finished"}]


def test_two_tool_replies_in_a_row_leave_no_empty_row(chat):
    state, stream = chat
    _tool_reply(state, "a")
    _tool_reply(state, "b")
    _publish(state, "token", turn_id="t", text="Finished")
    _complete(state)

    assert [r["kind"] for r in _rows(stream, "reply", "tool")] == [
        "tool",
        "tool",
        "reply",
    ]


def test_the_open_chat_is_told_to_take_the_row_out(chat):
    state, stream = chat
    first = stream.subscribe({})["events"][0]
    _tool_reply(state, "a")

    events = _events(stream, first)[1:]
    added = {
        event["data"]["id"]
        for event in events
        if event["type"] == "row.upsert" and event["data"]["kind"] == "reply"
    }
    taken_out = {e["data"]["id"] for e in events if e["type"] == "row.delete"}
    assert added and added == taken_out


@pytest.mark.parametrize("blank", ["", "  \n"])
def test_the_text_after_the_tool_has_the_id_the_saved_history_gives_it(chat, blank):
    state, stream = chat
    _tool_reply(state, "a", clean=blank)
    _publish(state, "token", turn_id="t", text="Finished")
    _complete(state)
    call = {
        "id": "a",
        "type": "function",
        "function": {"name": "read", "arguments": "{}"},
    }
    state._llm_service.conversation_history.extend(
        [
            ConversationMessage(
                role="assistant",
                content=blank,
                metadata={"turn_id": "t", "tool_calls": [call]},
            ),
            ConversationMessage(
                role="tool",
                content="text",
                metadata={"tool_call_id": "a", "is_error": False},
            ),
            ConversationMessage(
                role="assistant", content="Finished", metadata={"turn_id": "t"}
            ),
        ]
    )

    saved = _rows(ChatStreamService(state), "reply")
    assert [row["id"] for row in saved] == [ChatStreamService._reply_row_id(UID, "t")]
    assert [row["id"] for row in _rows(stream, "reply")] == [row["id"] for row in saved]


@pytest.mark.parametrize("stop_reason", ["end_turn", "cancelled"])
@pytest.mark.parametrize("raw", ["<read>file</read>", ""])
def test_a_turn_that_ends_after_the_tool_has_no_reply_row(chat, stop_reason, raw):
    state, stream = chat
    if raw:
        _tool_reply(state, "a", raw=raw)
    else:  # a harness turn can start with a tool, without any text event
        _publish(state, "tool_start", turn_id="t", tool_id="a", tool_name="read")
    _complete(state, stop_reason=stop_reason)

    assert [row["kind"] for row in _rows(stream, "reply", "tool")] == ["tool"]


def test_an_error_after_the_tool_is_still_shown(chat):
    state, stream = chat
    _tool_reply(state, "a")
    _publish(state, "error", turn_id="t", message="The provider refused the request.")
    _complete(state, stop_reason="error")

    replies = _rows(stream, "reply")
    assert [row["status"] for row in replies] == ["failed"]
    assert "The provider refused the request." in replies[0]["parts"][0]["text"]


@pytest.mark.parametrize("after_tool", [False, True])
def test_a_reply_that_is_really_empty_keeps_its_row(chat, after_tool):
    state, stream = chat
    if after_tool:
        _tool_reply(state, "a")
    _publish(state, "response", turn_id="t", text="")
    _complete(state)

    assert len(_rows(stream, "reply")) == 1


def test_text_before_the_tool_keeps_its_row_and_id(chat):
    state, stream = chat
    _publish(state, "response", turn_id="t", text="Before")
    before = _rows(stream, "reply")[0]["id"]
    _publish(state, "tool_start", turn_id="t", tool_id="a", tool_name="read")
    _publish(state, "token", turn_id="t", text="After")
    _complete(state)

    rows = _rows(stream, "reply", "tool")
    assert [row["kind"] for row in rows] == ["reply", "tool", "reply"]
    assert rows[0]["id"] == before
    assert rows[0]["parts"] == [{"type": "text", "text": "Before"}]


def test_text_before_a_reply_of_only_tools_is_settled_at_the_end(chat):
    state, stream = chat
    _tool_reply(state, "a", clean="Before", raw="Before<read>file</read>")
    _tool_reply(state, "b")
    _complete(state, stop_reason="end_turn")

    rows = _rows(stream, "reply", "tool")
    assert [row["kind"] for row in rows] == ["reply", "tool", "tool"]
    assert rows[0]["status"] == "completed"


@pytest.mark.parametrize(
    "part",
    [{"type": "text"}, {"type": "text", "text": None}, {"type": "text", "text": 123}],
)
def test_a_saved_text_part_without_text_does_not_stop_the_chat_from_loading(chat, part):
    state, stream = chat
    call = {
        "id": "a",
        "type": "function",
        "function": {"name": "read", "arguments": "{}"},
    }
    state._llm_service.conversation_history.append(
        ConversationMessage(
            role="assistant",
            content=[part],
            metadata={"turn_id": "t", "tool_calls": [call]},
        )
    )

    assert [row["kind"] for row in _rows(stream, "reply", "tool")] == ["tool"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("clean", "shared"), [("", True), ("A private answer", False)])
async def test_a_room_post_is_shared_when_the_turn_ends_on_its_tool_call(
    monkeypatch, clean, shared
):
    monkeypatch.setattr(EngineSession, "phone_notifier", None)
    agents = {"jade": Agent(), "ruby": Agent()}
    for key, agent in agents.items():
        agent.daemon.identity = key.title()
    monkeypatch.setattr(stream_routes, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    jade = agents["jade"]
    try:
        transport = httpx.ASGITransport(app=server.create_app())
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            await membership(client, "jade", "ruby")
            body = {"id": FIRST, "text": "Choose a cover"}
            sent = await client.post(
                "/sessions/jade/inputs",
                json={**body, "room_peer": "ruby", "room_exchange": EXCHANGE},
            )
            assert sent.status_code == 202
            await jade.drain()

        bus = jade.state._event_bus
        service, tap = bus.get_service("chat_stream"), bus.get_service("display_tap")

        def publish(kind, **fields):
            for listener in tap.listeners:
                listener({"type": kind, "request_id": FIRST, "turn_id": "t", **fields})

        publish("turn_start", input_source="web")
        assert "result" in service.post_to_room(FIRST, FIRST, "Use the blue cover.")
        publish("token", text="<post>Use the blue cover.</post>")
        publish("response", text=clean)
        publish("tool_start", tool_id="a", tool_name="post")
        publish("tool_result", tool_id="a", success=True)
        publish("turn_complete", stop_reason="end_turn")

        rows = service._rows[service._conversation_uid()]
        assert ("room-post-" + FIRST in rows) is shared
    finally:
        for agent in agents.values():
            await agent.runtime.close()
