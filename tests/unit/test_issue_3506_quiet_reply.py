"""A reply that is only a period says "that was not for me": the chat shows nothing for it (#3506).

Its row has no parts at all. A reply the model really left empty keeps a blank text part,
and the page says so (#2745).
"""

from types import SimpleNamespace

import pytest

from kollabor.llm.streaming_handler import StreamingHandler
from kollabor.state.chat_stream import ChatStreamService
from kollabor_events.data_models import ConversationMessage
from kollabor_tui.display_tap import DisplayTap
from unit.test_chat_stream_producers import _events, _publish, _State

QUIET = []
EMPTY = [{"type": "text", "text": ""}]

# What the history keeps of a reply, by who gave it.
AGENT_CLI = {"provider": "acp", "acp_turn_key": "key-1"}
OWN_AGENT = {"voice_turn_id": "voice-mode"}


def replies(rows):
    return [row["parts"] for row in rows if row["kind"] == "reply"]


@pytest.mark.parametrize(
    ("streamed", "saved", "metadata", "parts"),
    [
        ("", ".", {**AGENT_CLI, "display_content": ""}, QUIET),
        ("", "\n.\n", {**AGENT_CLI, "display_content": ""}, QUIET),
        (".", ".", OWN_AGENT, QUIET),
        ("", ".", OWN_AGENT, QUIET),
        ("", "", AGENT_CLI, EMPTY),
        ("", "", OWN_AGENT, EMPTY),
        (".", ".", AGENT_CLI, [{"type": "text", "text": "."}]),  # nobody listened: an answer
    ],
)
def test_a_quiet_reply_has_no_parts_live_or_after_a_reload(streamed, saved, metadata, parts):
    state = _State()
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    first = stream.subscribe({})["events"][0]
    of_turn = {"turn_id": "t", "acp_turn_key": metadata.get("acp_turn_key")}
    _publish(state, "turn_start", request_id="input", **of_turn)
    if streamed:
        _publish(state, "token", text=streamed, **of_turn)
    state._llm_service.conversation_history.append(
        ConversationMessage(role="assistant", content=saved, metadata={"turn_id": "t", **metadata})
    )
    _publish(state, "turn_complete", request_id="input", stop_reason="end_turn", **of_turn)

    ended = [
        e["data"]["parts"] for e in _events(stream, first)[1:]
        if e["type"] == "row.upsert" and e["data"]["kind"] == "reply" and e["data"]["status"] == "completed"
    ]
    assert ended and ended[-1] == parts
    if parts == QUIET:
        assert EMPTY not in ended  # the page never says "empty", not for a moment
    assert replies(stream.subscribe({})["events"][0]["data"]["rows"]) == [parts]
    assert replies(ChatStreamService(state).subscribe({})["events"][0]["data"]["rows"]) == [parts]


@pytest.fixture
def writes(monkeypatch):
    """What the open pages get while Kollab's own agent writes `chunks`."""
    token_io = SimpleNamespace(start_receiving=lambda: None, add_chunk=lambda _count: None)
    monkeypatch.setattr("kollabor.llm.streaming_handler.get_token_io_state", lambda: token_io)

    def write(*chunks, listening=True):
        tap = DisplayTap()
        tap.update_thinking = lambda *_args: None
        handler = StreamingHandler(
            SimpleNamespace(_profile=None),
            SimpleNamespace(start_streaming_response=lambda: None),
            tap,
            listening=lambda: listening,
        )
        for chunk in chunks:
            handler._stream_response_chunk(chunk)
        return [e["text"] for e in tap.get_snapshot() if e["type"] == "token"]

    return write


def test_a_period_waits_until_more_text_comes(writes):
    assert writes(".") == writes("\n", ".", "\n") == []
    assert writes(".", "env has it") == [".env has it"]
    assert writes("Yes", ".") == ["Yes", "."]


def test_without_a_listener_a_period_is_text_like_any_other(writes):
    assert writes(".", listening=False) == ["."]
