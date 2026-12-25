"""Steering delivery remains accepted even if recording its history fails (#583)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("submission", "expected"),
    [
        ({"status": "injected", "request_id": "r"}, {"accepted": True, "reason": "", "request_id": "r"}),
        ({"status": "queued"}, {"accepted": True, "reason": ""}),
        ({"status": "submitted"}, {"accepted": True, "reason": ""}),
        ({"status": "rejected", "reason": "queue_full"}, {"accepted": False, "reason": "queue_full"}),
    ],
)
async def test_state_admission_results(submission, expected):
    service = object.__new__(LocalStateService)
    service._llm_service = SimpleNamespace(submit_human_input=AsyncMock(return_value=submission))
    assert await service.send_message("hello") == expected


@pytest.mark.asyncio
async def test_delivered_steering_stays_accepted_when_history_write_fails(caplog):
    extension = SimpleNamespace(ext_method=AsyncMock(return_value={}))
    runner = ACPRunner(ACPProfile("test", ("test",)))
    runner.session_id = "session"
    runner.initialize_metadata = {"steering": {"supported": True}}
    runner._active_turn_id = runner._active_generation = 1
    runner._active_context = SimpleNamespace(thread_id=None, origin={}, request_id="active", turn_id=1)
    runner._connection = extension
    manager = SimpleNamespace(add_message=AsyncMock())
    def fail_history(*args, **kwargs):
        raise OSError("history write failed")
    manager.add_message = fail_history
    llm_for_history = SimpleNamespace(conversation_manager=manager)
    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator._runner = runner
    orchestrator._parents = {}
    orchestrator.event_bus = SimpleNamespace(get_service=lambda name: llm_for_history)
    acp = SimpleNamespace(
        steer=orchestrator.steer, admit=runner.admit,
        supports_image_input=False, voice_rules_epochs=set(),
    )
    llm = object.__new__(LLMService)

    async def submit(message, **kwargs):
        return await llm._admit_acp(
            acp, {"message": message, "request_id": kwargs["request_id"]}, "state_rpc"
        )

    state = object.__new__(LocalStateService)
    state._llm_service = SimpleNamespace(submit_human_input=submit)
    result = await state.send_message("steering probe", request_id="probe")

    assert result == {"accepted": True, "reason": "", "request_id": "probe"}
    assert extension.ext_method.await_count == 1
    assert runner._queue.empty()
    assert "history" in caplog.text.lower()
