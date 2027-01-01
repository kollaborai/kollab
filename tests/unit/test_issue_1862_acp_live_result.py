"""ACP tool cards retain their structured payload in live chat."""

from kollabor.state.chat_stream import ChatStreamService
from tests.unit.test_chat_stream_producers import _publish, _snapshot_rows, _State


def test_live_acp_tool_result_keeps_harness_envelope():
    state = _State()
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    payload = {
        "toolCallId": "edit-1",
        "title": "Edit checkout.py",
        "kind": "edit",
        "status": "completed",
        "rawInput": {"path": "checkout.py"},
        "rawOutput": "Updated checkout.py",
        "content": [
            {
                "type": "diff",
                "path": "checkout.py",
                "oldText": "before",
                "newText": "after",
            }
        ],
    }
    _publish(
        state,
        "tool_start",
        turn_id="turn",
        tool_id="edit-1",
        tool_name=payload["title"],
        input=payload["rawInput"],
    )
    _publish(
        state,
        "tool_result",
        turn_id="turn",
        tool_id="edit-1",
        tool_name=payload["title"],
        success=True,
        output=payload["rawOutput"],
        metadata={"acp": payload},
    )
    _, rows = _snapshot_rows(stream)
    result = next(row for row in rows if row["kind"] == "tool")["parts"][0]["result"]
    assert result["metadata"]["acp"] == payload
    assert result["output"] == payload["rawOutput"]
