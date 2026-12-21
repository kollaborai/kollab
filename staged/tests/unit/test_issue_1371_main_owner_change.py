"""A stale ACP steering receipt is rejected without a second admission."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.llm.llm_coordinator import LLMService


class _ACPDaemon:
    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def ext_method(self, _method, _params):
        self.entered.set()
        await self.release.wait()
        return None


@pytest.mark.asyncio
async def test_owner_change_during_send_now_steer_does_not_admit_again():
    runner = ACPRunner(ACPProfile("issue-1371-owner", ("unused",)))
    runner.session_id = "session-A"
    runner.generation = 7
    runner._active_generation = 7
    runner._active_turn_id = 12
    runner._active_context = SimpleNamespace(
        request_id="active-A",
        turn_id=12,
        thread_id="thread-A",
        origin={"operator": True},
    )
    runner.initialize_metadata = {"steering": {"supported": True}}
    daemon = _ACPDaemon()
    runner._connection = daemon

    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator._runner = runner
    orchestrator._parents = {}
    acp = SimpleNamespace(
        active=True,
        runner=runner,
        supports_image_input=False,
        voice_rules_epochs=set(),
        steer=orchestrator.steer,
        admit=runner.admit,
    )
    service = object.__new__(LLMService)
    request = asyncio.create_task(
        service._admit_acp(
            acp,
            {"message": "send now B", "request_id": "client-B"},
            "state_rpc",
        )
    )
    try:
        await asyncio.wait_for(daemon.entered.wait(), timeout=1)
        runner._active_context = SimpleNamespace(
            request_id="replacement-C",
            turn_id=13,
            thread_id="thread-A",
            origin={"operator": True},
        )
        runner._active_turn_id = 13
        runner._active_generation = 8
        runner.generation = 8
        runner.session_id = "session-B"
        daemon.release.set()

        result = await asyncio.wait_for(request, timeout=1)

        assert result == {"status": "rejected", "reason": "steering_unconfirmed"}
        assert runner._queue.empty()
    finally:
        daemon.release.set()
        request.cancel()
        await asyncio.gather(request, return_exceptions=True)
