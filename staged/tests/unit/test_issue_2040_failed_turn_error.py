"""A failed engine turn shows one actionable error in its reply row (#2040)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

from kollabor.state.chat_stream import ChatStreamService


class _DisplayTap:
    def __init__(self) -> None:
        self.listener: Callable[[dict[str, Any]], None] | None = None

    def get_service(self, name: str) -> _DisplayTap | None:
        return self if name == "display_tap" else None

    def add_listener(self, listener: Callable[[dict[str, Any]], None]) -> None:
        self.listener = listener

    def remove_listener(self, listener: Callable[[dict[str, Any]], None]) -> None:
        if self.listener is listener:
            self.listener = None

    def emit(self, event: dict[str, Any]) -> None:
        assert self.listener is not None
        self.listener(event)


def test_engine_error_is_rendered_once_in_the_failed_turn_row() -> None:
    tap = _DisplayTap()
    state = SimpleNamespace(
        _event_bus=tap,
        _llm_service=SimpleNamespace(conversation_history=[]),
        get_conversation_uid=lambda: "issue-2040",
        chat_stream_snapshot=lambda: {"rows": [], "turns": [], "inputs": [], "older": None},
    )
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    tap.emit({"type": "turn_start", "turn_id": "turn-2040", "request_ids": ["web-2040"]})
    tap.emit({
        "type": "user_message",
        "turn_id": "turn-2040",
        "request_id": "web-2040",
        "request_ids": ["web-2040"],
        "text": "Run the requested task.",
        "operator_inputs": [{"request_id": "web-2040", "text": "Run the requested task."}],
    })
    tap.emit({
        "type": "error",
        "turn_id": "turn-2040",
        "request_ids": ["web-2040"],
        "message": "The engine could not finish this turn.",
    })
    tap.emit({
        "type": "turn_complete",
        "turn_id": "turn-2040",
        "request_ids": ["web-2040"],
        "stop_reason": "error",
    })

    rows = stream._snapshot("issue-2040")["rows"]
    reply = next(row for row in rows if row["kind"] == "reply")
    user_input = next(row for row in rows if row["kind"] == "input")

    assert reply["status"] == "failed"
    assert reply["parts"] == [{"type": "text", "text": "The engine could not finish this turn."}]
    assert user_input["status"] == "failed"
    assert not any(row["kind"] == "marker" for row in rows)
