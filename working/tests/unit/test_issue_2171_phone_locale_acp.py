"""A phone turn to an ACP agent carries the locale line to the agent only (#2171)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm import acp_orchestrator as orchestrator_module
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.llm_coordinator import LLMService

TOKYO_LINE = "The user is on their phone: time zone Asia/Tokyo, language ja-JP."


def _runner():
    runner = ACPRunner(ACPProfile("test", ("test",)))
    runner.session_id = "session"
    runner.capabilities = {"promptCapabilities": {"image": False}}
    runner._connection = SimpleNamespace(
        prompt=AsyncMock(return_value=SimpleNamespace(stopReason="end_turn")),
        ext_method=AsyncMock(),
    )
    return runner


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt_context", [TOKYO_LINE, None])
async def test_coordinator_hands_the_phone_line_to_the_acp_admission(prompt_context):
    runner = _runner()
    seen = {}

    def admit(text, **kwargs):
        seen.update(kwargs)
        return runner.admit(text, request_id=kwargs["request_id"], source=kwargs["source"])

    acp = SimpleNamespace(supports_image_input=False, steer=AsyncMock(return_value=False), admit=admit)
    data = {"message": "what time is it", "request_id": "phone-turn"}
    if prompt_context is not None:
        data["prompt_context"] = prompt_context

    result = await object.__new__(LLMService)._admit_acp(acp, data, "state_rpc")

    assert result["status"] == "queued"
    assert seen.get("prompt_context") == prompt_context


def test_orchestrator_sends_the_line_to_the_agent_but_records_the_plain_message():
    bus = SimpleNamespace(get_service=lambda name: None, register_service=lambda *args: None)
    orchestrator = orchestrator_module.ACPOrchestrator(bus)
    runner = MagicMock()
    runner.admit.return_value = MagicMock(generation=1, turn_id=1)
    orchestrator._runner = runner
    orchestrator._conversation_id = lambda: "conversation"
    orchestrator._start_completion = MagicMock()
    orchestrator._record_user = MagicMock()

    orchestrator.admit(
        "what time is it", request_id="phone-turn", source="state_rpc", prompt_context=TOKYO_LINE
    )

    sent = runner.admit.call_args.args[0]
    assert sent.startswith(TOKYO_LINE)
    assert sent.endswith("what time is it")
    assert orchestrator._record_user.call_args.args[1] == "what time is it"
