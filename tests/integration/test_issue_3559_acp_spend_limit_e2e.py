"""Exercise the engine HTTP routes and an ACP runner without starting a server."""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import messages, permissions

from kollabor.llm import acp_orchestrator as module
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor_agent.spend_limit import SpendLimit


@pytest.mark.asyncio
async def test_http_limit_holds_an_acp_prompt_until_raised(tmp_path, monkeypatch):
    stats = {"total_cost_usd": 0.0}
    llm = SimpleNamespace(session_stats=stats, message_display_service=None)
    bus = Mock()
    bus.get_service.side_effect = lambda name: llm if name == "llm_service" else None
    acp = ACPOrchestrator(bus)
    llm.spend_limit = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: acp.reports_cost is not False)
    runner = ACPRunner(ACPProfile("scripted", ("unused",)))
    runner.session_id = "scripted-session"
    acp._runner = runner
    runner.before_prompt = acp._wait_for_limit
    entered, release, admitted = asyncio.Event(), asyncio.Event(), asyncio.Event()
    prompts = []

    async def poll(_seconds):
        entered.set()
        await release.wait()

    class Adapter:
        async def prompt(self, *, session_id, prompt):
            prompts.append(prompt[0].text)
            if len(prompts) == 1:
                acp._count_spend_report({"currency": "USD", "amount": 2})
            return SimpleNamespace(stopReason="end_turn")

    class State:
        async def set_spend_limit(self, amount):
            llm.spend_limit.set(amount)
            if not llm.spend_limit.paused:
                release.set()
            return llm.spend_limit.state()

    class Session:
        alive = True
        state = State()
        spend_limit = None

        def __init__(self):
            self.queues = []

        def subscribe(self):
            queue = asyncio.Queue()
            self.queues.append(queue)
            return queue

        def unsubscribe(self, queue):
            if queue in self.queues:
                self.queues.remove(queue)

        async def send_message(self, text, **kwargs):
            admission = runner.admit(text, request_id=kwargs["request_id"], source="user")
            if text == "waiting":
                admitted.set()

            def completed(future):
                try:
                    reason = future.result().stop_reason
                except Exception as exc:
                    reason = f"error: {exc}"
                for queue in self.queues:
                    queue.put_nowait({"type": "turn_complete", "request_id": admission.request_id,
                                      "stop_reason": reason})

            admission.future.add_done_callback(completed)
            return {"accepted": True, "request_id": admission.request_id}

    session = Session()
    runner._connection = Adapter()
    runner._worker = asyncio.create_task(runner._drain_queue())
    monkeypatch.setattr(module, "spend_poll_sleep", poll)
    monkeypatch.setattr(messages, "get_session_registry", lambda: {"chat": session})
    monkeypatch.setattr(permissions, "get_session_registry", lambda: {"chat": session})
    app = FastAPI()
    app.include_router(messages.router)
    app.include_router(permissions.router)
    try:
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
            response = await client.put("/sessions/chat/spend-limit", json={"limit_usd": 1})
            assert response.json()["limit_usd"] == 1
            first = await client.post("/sessions/chat/message", json={"content": "first", "request_id": "one"})
            assert '"stop_reason":"end_turn"' in first.text.replace(" ", "")
            waiting = asyncio.create_task(client.post(
                "/sessions/chat/message", json={"content": "waiting", "request_id": "two"}
            ))
            await entered.wait()
            await admitted.wait()
            assert prompts == ["first"]
            assert not waiting.done()
            raised = await client.put("/sessions/chat/spend-limit", json={"limit_usd": 5})
            assert raised.json()["used_usd"] == 2
            answer = await waiting
            assert '"stop_reason":"end_turn"' in answer.text.replace(" ", "")
            assert prompts == ["first", "waiting"]
    finally:
        release.set()
        runner._worker.cancel()
        await asyncio.gather(runner._worker, *acp._spend_grace_tasks, return_exceptions=True)
