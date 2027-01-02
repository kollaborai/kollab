"""A chat message that waits in the agent's queue finds the provider that was fixed since (#3353).

Every client sends into this queue: the web UI, the phone and a chat on another computer. So the agent looks for a
provider here, right before it hands a message over, and no page has to know which one the chat runs on.
"""

from __future__ import annotations

import asyncio

import pytest

from kollabor.state.web_message_queue_runtime import register_web_message_queue_runtime
from kollabor_rpc import RpcServer

from .test_web_message_queue_supervisor_lifecycle import _call, _enqueue_one, _State


class _Agent(_State):
    """Notes what happens, in order."""

    def __init__(self) -> None:
        super().__init__(processing=False)
        self.order: list[str] = []
        self.started = asyncio.Event()
        self.ready = asyncio.Event()
        self.both_sent = asyncio.Event()

    async def use_ready_provider(self) -> None:
        self.order.append("provider")
        self.started.set()
        await self.ready.wait()

    async def submit_queue_message(self, message, *, queue_handoff, batch_lease=None):
        self.order.append("message")
        result = await super().submit_queue_message(message, queue_handoff=queue_handoff, batch_lease=batch_lease)
        if len(self.dispatches) == 2:
            self.both_sent.set()
        return result


async def _until(event: asyncio.Event) -> None:
    await asyncio.wait_for(event.wait(), 60)  # only a hang takes that long


async def _close(runtime) -> None:
    assert await runtime.close(timeout=60)  # as above


@pytest.mark.asyncio
async def test_the_agent_looks_for_a_provider_before_it_takes_a_message():
    agent, server = _Agent(), RpcServer()
    runtime = register_web_message_queue_runtime(server, agent)
    try:
        first = await _enqueue_one(server)
        await _until(agent.started)
        # A harness can take a minute to start. The next message is accepted meanwhile, and stays behind the first.
        second = await _enqueue_one(server)
        assert agent.order == ["provider"]

        agent.ready.set()
        await _until(agent.both_sent)
    finally:
        await _close(runtime)

    assert agent.order == ["provider", "message"] * 2
    assert [handoff.request_id for _, handoff, _ in agent.dispatches] == first["request_ids"] + second["request_ids"]


@pytest.mark.asyncio
async def test_a_message_removed_during_the_search_does_not_hold_the_next_one_back():
    agent, server = _Agent(), RpcServer()
    runtime = register_web_message_queue_runtime(server, agent)
    try:
        first = await _enqueue_one(server)
        await _until(agent.started)
        second = await _enqueue_one(server)
        chat = {"expected_conversation_uid": "conversation-a"}
        minted = await _call(server, "state.web_queue.allocate_ids", {**chat, "item_count": 1})
        operation = minted["result"]["operation_ids"][0]
        removal = {**chat, "operation_id": operation, "request_id": first["request_ids"][0]}
        assert (await _call(server, "state.web_queue.remove_item", removal))["error"] is None

        agent.ready.set()
        await _until(agent.dispatched)
    finally:
        await _close(runtime)

    assert [handoff.request_id for _, handoff, _ in agent.dispatches] == second["request_ids"]


@pytest.mark.asyncio
async def test_an_empty_queue_looks_for_nothing():
    agent, server = _Agent(), RpcServer()
    agent.ready.set()
    runtime = register_web_message_queue_runtime(server, agent)
    try:
        await _enqueue_one(server)
        await _until(agent.dispatched)
        await asyncio.wait_for(runtime._dispatch_known_scopes(), 60)  # what each wake of the queue runs
    finally:
        await _close(runtime)

    assert agent.order == ["provider", "message"]


@pytest.mark.asyncio
async def test_a_search_that_fails_does_not_hold_the_message_back():
    """Its reply says what is missing; a message that stays in the queue says nothing."""
    agent, server = _Agent(), RpcServer()

    async def fails() -> None:
        raise OSError("the config cannot be read")

    agent.use_ready_provider = fails
    runtime = register_web_message_queue_runtime(server, agent)
    try:
        await _enqueue_one(server)
        await _until(agent.dispatched)
    finally:
        await _close(runtime)

    assert agent.order == ["message"]
