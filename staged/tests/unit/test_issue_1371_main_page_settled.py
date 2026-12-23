"""Joined ACP inputs settle the current chat-stream state after turn end."""

from types import SimpleNamespace

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.state.chat_stream import ChatStreamService
from kollabor_tui.display_tap import DisplayTap


class _QueueRuntime:
    async def input_scope(self, conversation_uid):
        return ("scope", conversation_uid, "principal")

    async def add_input(self, params):
        return {"accepted": True, "id": params["id"], "state": "queued"}


class _Bus:
    def __init__(self):
        self.tap = DisplayTap()
        self.tap.conversation_source = lambda: "conversation-a"
        self.services = {
            "display_tap": self.tap,
            "web_message_queue_runtime": _QueueRuntime(),
            "llm_service": SimpleNamespace(
                conversation_manager=None,
                conversation_history=[],
                message_display_service=None,
            ),
        }

    def get_service(self, name):
        return self.services.get(name)


class _State:
    def __init__(self):
        self._event_bus = _Bus()
        self.snapshot_rows = []

    def get_conversation_uid(self):
        return "conversation-a"

    def chat_stream_snapshot(self):
        return {"rows": self.snapshot_rows, "turns": [], "inputs": []}


class _ACPDaemon:
    async def ext_method(self, _method, _params):
        return None


@pytest.mark.asyncio
async def test_joined_acp_inputs_and_turn_are_terminal_after_completion():
    state = _State()
    stream = ChatStreamService(state)
    stream.attach_display_tap()
    await stream.add_input({"id": "active-A", "text": "start", "attachments": []})
    await stream.add_input({"id": "client-B", "text": "continue", "attachments": []})

    runner = ACPRunner(ACPProfile("issue-1371-settle", ("unused",)))
    runner.session_id = "session-A"
    runner.generation = 7
    runner._active_generation = 7
    runner._active_turn_id = 4
    runner._active_context = SimpleNamespace(
        request_id="active-A",
        turn_id=4,
        thread_id="thread-A",
        origin={"operator": True},
    )
    runner.initialize_metadata = {"steering": {"supported": True}}
    runner._connection = _ACPDaemon()
    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator.event_bus = state._event_bus
    orchestrator._runner = runner
    orchestrator._parents = {}

    state._event_bus.tap.publish(
        {"type": "turn_start", "request_id": "active-A", "turn_id": 4}
    )
    await orchestrator.steer(
        "continue",
        origin={"operator": True},
        thread_id="thread-A",
        request_id="client-B",
    )
    state._event_bus.tap.publish(
        {
            "type": "turn_complete",
            "request_id": "active-A",
            "turn_id": 4,
            "stop_reason": "end_turn",
        }
    )

    snapshot = stream.subscribe({"after": None, "conversation_uid": None})[
        "events"
    ][0]["data"]
    inputs = {item["id"]: item for item in snapshot["inputs"]}

    assert inputs["active-A"]["state"] == "ended"
    assert inputs["client-B"]["state"] == "ended"
    assert inputs["active-A"]["outcome"] == "completed"
    assert inputs["client-B"]["outcome"] == "completed"
    assert snapshot["turns"] == [
        {
            "turn_id": "4",
            "state": "ended",
            "input_ids": ["active-A", "client-B"],
        }
    ]
