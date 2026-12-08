"""ACP task tags stay out of the live preview while a reply streams (#2322)."""

from types import SimpleNamespace

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator


@pytest.mark.parametrize(
    "markup",
    [
        '<task_checkpoint id="task-1">progress</task_checkpoint>',
        "<task_checkpoint id='task-1'>progress</task_checkpoint>",
    ],
)
def test_live_preview_does_not_show_unexecuted_hub_task_markup(markup):
    class Display:
        renderer = SimpleNamespace(pipe_mode=False)

        def __init__(self):
            self.previews = []

        def start_streaming_response(self):
            pass

        def show_loading(self, text):
            self.previews.append(text)

        def hide_loading(self):
            pass

        def end_streaming_response(self):
            pass

        def display_complete_response(self, **_kwargs):
            pass

    display = Display()
    llm = SimpleNamespace(message_display_service=display)
    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator._runner = SimpleNamespace(session_id="session")
    orchestrator._observed_turns = {}
    orchestrator._display_turn = None
    orchestrator._usage_display_turn = None
    orchestrator.event_bus = SimpleNamespace(get_service=lambda _name: llm)

    orchestrator._on_runner_update({
        "kind": "turn_start", "request_id": "request", "turn_id": 1, "generation": 1,
    })
    orchestrator._on_runner_update({
        "kind": "text",
        "request_id": "request",
        "turn_id": 1,
        "text": markup,
    })

    assert display.previews
    assert all("<task_checkpoint" not in preview for preview in display.previews)
