"""Hub request replies from ACP must not expose unexecuted task tags (#2322)."""

from types import SimpleNamespace

import pytest

from kollabor.llm.acp_orchestrator import ACPOrchestrator


@pytest.mark.asyncio
async def test_hub_requester_gets_explanation_instead_of_unexecuted_task_tag():
    replies = []

    async def on_completion(**values):
        replies.append(values["text"])

    orchestrator = object.__new__(ACPOrchestrator)
    orchestrator.hub_plugin = SimpleNamespace(on_acp_completion=on_completion)
    raw = '<task_checkpoint id="task-1">progress</task_checkpoint>'

    await orchestrator._notify_hub_completion(
        request_id="request-1",
        turn_id=1,
        thread_id="thread-1",
        source="hub",
        text=raw,
        end_frame={"stopReason": "end_turn"},
    )

    assert raw not in replies[0]
    assert "not executed" in replies[0]
    assert "task_checkpoint" in replies[0]
    assert "progress" in replies[0]
