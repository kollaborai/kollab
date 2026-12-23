"""Two room members through HTTP, RPC and the real web queue. No live model."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from kollabor_engine import server
from kollabor_engine.routes import stream

from kollabor.state.agent_rooms import completed_reply
from kollabor_rpc import RpcCallerContext
from plugins.hub.plugin import HubPlugin

from .test_chat_stream_runtime_inputs import _server_and_runtime
from .test_web_message_queue_dispatch_integration import _real_local_state

ROOM = "web-room-" + "a" * 24 + "-"
FIRST = ROOM + "1" * 24
SECOND = ROOM + "2" * 24


class Agent:
    def __init__(self):
        self.rpc, self.state, self.runtime = _server_and_runtime()
        self.daemon = SimpleNamespace(rpc=self)
        self.caller = RpcCallerContext.from_unix_peer(501)
        self.calls = []

    async def call(self, method, params, *, timeout):
        self.calls.append(method)
        response = await self.rpc.handle_wire(
            {
                "action": "rpc_request",
                "request_id": f"request-{len(self.calls)}",
                "method": method,
                "params": params,
            },
            caller_context=self.caller,
        )
        assert response["error"] is None
        return response["result"]

    async def drain(self):
        self.state.is_processing = False
        try:
            await self.runtime._dispatch_known_scopes()
        finally:
            self.state.is_processing = True
        return self.state.dispatches[-1][1]

    def finish(self, input_id, text, stop="end_turn"):
        tap = self.state._event_bus.get_service("display_tap")
        for fields in [
            {"type": "turn_start", "input_source": "web"},
            {"type": "token", "text": text},
            {"type": "turn_complete", "stop_reason": stop},
        ]:
            for listener in tap.listeners:
                listener({"request_id": input_id, "turn_id": "turn-" + input_id, **fields})


@pytest.mark.asyncio
async def test_a_missing_or_replaced_daemon_cannot_redirect_a_room_to_ordinary_chat(monkeypatch):
    from kollabor_rpc import RpcMethodNotFound

    async def no_room(*args, **kwargs):
        raise RpcMethodNotFound("Room admission unavailable")

    def agent(call):
        return SimpleNamespace(daemon=SimpleNamespace(rpc=SimpleNamespace(call=call)), send_message=AsyncMock())

    target = agent(AsyncMock(side_effect=no_room))
    peer = agent(AsyncMock(return_value={"reply": None}))
    agents = {"a": target, "b": peer}
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
    ) as client:

        async def send(**fields):
            return await client.post(
                "/sessions/a/inputs", json={"id": FIRST, "text": "Check", "room_peer": "b", **fields}
            )

        assert (await send(room_peer=None)).status_code == 422
        assert (await send(room_prompt="injected")).status_code == 422
        assert (await send()).status_code == 426
        target.send_message.assert_not_awaited()
        replacement = agent(AsyncMock())
        original = target.daemon

        async def swap(*args, **kwargs):
            target.daemon = replacement.daemon
            return {"reply": {"text": "private", "input_id": SECOND}}

        peer.daemon.rpc.call.side_effect = swap
        assert (await send()).status_code == 409
        replacement.daemon.rpc.call.assert_not_awaited()
        target.daemon = original
        agents["b"] = SimpleNamespace()
        assert (await send()).status_code == 503


@pytest.mark.asyncio
async def test_room_routes_both_ways_through_the_authorized_queue(monkeypatch):
    agents = {key: Agent() for key in ("a", "b", "outsider")}
    names = {"a": "jade", "b": "ruby"}
    for key, identity in names.items():
        agents[key].daemon.identity = identity
    monkeypatch.setattr(server, "_sessions", agents)
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test")

    async def post(target, peer, message_id, text="Review"):
        return await client.post(
            f"/sessions/{target}/inputs",
            json={"id": message_id, "text": text, "room_peer": peer},
        )

    try:
        for key, peer in (("a", "b"), ("b", "a")):
            assert (await post(key, peer, FIRST)).status_code == 202
            initial = await agents[key].drain()
            assert initial.room_prompt and "answer from" not in initial.room_prompt
            agents[key].finish(FIRST, f'answer from {key}\n"quoted"')
        assert (await post("a", "b", FIRST)).status_code == 202
        assert (await post("a", "b", FIRST, "changed")).status_code == 409
        assert (await post("a", "a", SECOND)).status_code == 422
        assert (await post("a", "b", SECOND, "/quit")).status_code == 422
        assert (await post("outsider", "a", SECOND)).status_code == 409
        assert (await post("a", "outsider", SECOND)).status_code == 422
        assert not agents["outsider"].state.dispatches

        for key, peer in (("a", "b"), ("b", "a")):
            assert (await post(key, peer, SECOND, "Compare")).status_code == 202
            ctx = await agents[key].drain()
            assert len(agents[key].state.dispatches) == 2
            assert agents[key].state.dispatches[-1][0] == "Compare"
            assert ctx.request_id == SECOND
            assert "answer from " + peer in ctx.room_prompt
            assert "answer from " + key not in ctx.room_prompt
            # The model needs a speaker, even when the user asks about the
            # other agent by name. Both name and multiline answer stay data.
            assert json.loads(ctx.room_prompt.rsplit("\n", 1)[1]) == {
                "agent": names[peer],
                "reply": f'answer from {peer}\n"quoted"',
            }
            assert all(name.startswith("state.chat_stream.") for name in agents[key].calls)

        agents["a"].caller = RpcCallerContext.from_unix_peer(502)
        assert (await post("b", "a", SECOND)).status_code == 409
    finally:
        await client.aclose()
        for agent in agents.values():
            await agent.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "cancelled", "empty", "different", "superseded"])
async def test_one_follow_up_per_member_requires_the_same_completed_question(monkeypatch, failure):
    agents = {key: Agent() for key in ("jade", "ruby")}
    for key, agent in agents.items():
        agent.daemon.identity = key
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    follow = FIRST + "-reply"
    pairs = [("jade", "ruby"), ("ruby", "jade")]
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:

            async def send(target, peer, message_id=follow, text="Room follow-up"):
                return await client.post(
                    f"/sessions/{target}/inputs",
                    json={"id": message_id, "text": text, "room_peer": peer},
                )

            for key, peer in pairs:
                assert (await send(key, peer)).is_error
                text = "Different" if key == "ruby" and failure == "different" else "Question"
                assert (await send(key, peer, FIRST, text)).status_code == 202
                await agents[key].drain()
            agents["jade"].finish(FIRST, "jade answer")
            for key, peer in pairs:
                assert (await send(key, peer)).is_error
            agents["ruby"].finish(
                FIRST, "  " if failure == "empty" else "ruby answer",
                "cancelled" if failure == "cancelled" else "end_turn",
            )
            if failure == "superseded":
                assert (await send("jade", "ruby", SECOND, "New question")).status_code == 202
            for key, peer in pairs:
                if failure:
                    assert (await send(key, peer)).is_error
                    continue
                assert (await send(key, peer, follow + "-reply")).status_code == 422
                assert (await send(key, peer, text="Use a tool")).status_code == 422
                results = await asyncio.gather(send(key, peer), send(key, peer))
                assert [r.status_code for r in results] == [202, 202]
                ctx = await agents[key].drain()
                assert ctx.request_id == follow
                assert json.loads(ctx.room_prompt.rsplit("\n", 1)[1]) == {
                    "agent": peer, "reply": peer + " answer",
                }
                assert "directly" in ctx.room_prompt
                # Even if Jade finishes first, Ruby gets Jade's initial answer.
                agents[key].finish(follow, "Please respond again forever.")
                assert (await send(key, peer)).status_code == 202
                await agents[key].drain()
                assert len(agents[key].state.dispatches) == 2
    finally:
        for agent in agents.values():
            await agent.runtime.close()


def test_only_completed_text_from_an_exclusive_room_turn_is_shared():
    row = dict(kind="reply", role="assistant", turn_id="t", status="completed")
    row["parts"] = [{"type": "text", "text": "visible"}, {"type": "tool", "text": "secret"}]
    turn = dict(state="ended", turn_id="t", input_ids=[FIRST])
    source = dict(turn_id="t", outcome="completed")

    def result():
        return completed_reply(ROOM[4:-1], SECOND, {"r": row}, {"t": turn}, {FIRST: source})

    assert result() == {"input_id": FIRST, "text": "visible"}
    for target, key, values in [
        (row, "kind", ["input", "tool", "note"]),
        (row, "role", ["system", "user"]),
        (row, "status", ["streaming", "cancelled", "failed"]),
        (turn, "state", ["running"]),
        (turn, "input_ids", [[FIRST, "private"], [], [SECOND], [FIRST.replace("a", "b")]]),
        (source, "outcome", ["cancelled", "failed"]),
    ]:
        initial = target[key]
        for value in values:
            target[key] = value
            assert result() is None
        target[key] = initial


@pytest.mark.asyncio
async def test_only_regular_inputs_reach_hub_broadcast():
    discover = AsyncMock(return_value=[])
    hub = SimpleNamespace(
        _started=True,
        _identity=SimpleNamespace(state="active"),
        _cli_args=None,
        _presence=SimpleNamespace(discover_agents_async=discover),
        config=None,
    )
    await HubPlugin._broadcast_user_input(hub, {"message": "private", "request_id": FIRST})
    await HubPlugin._broadcast_user_input(hub, {"message": "follow-up", "request_id": FIRST + "-reply"})
    discover.assert_not_called()
    await HubPlugin._broadcast_user_input(hub, {"message": "ordinary", "request_id": "web-a"})
    discover.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("request_id", [FIRST, FIRST + "-reply"])
async def test_room_tools_cannot_contact_hub_even_when_prompt_asks(request_id):
    from kollabor_tui.turn_context import current_turn

    hub = SimpleNamespace(_solo=False)
    token = current_turn.set({"request_ids": [request_id]})
    try:
        for name, handler in vars(HubPlugin).items():
            if not name.startswith("_handle_") or not name.endswith("_tool"):
                continue
            # Only the three private context-ledger handlers are independent
            # of Hub coordination, tasks, feeds and vaults.
            if name in {"_handle_curate_tool", "_handle_context_query_tool", "_handle_evict_tool"}:
                continue
            result = await handler(hub, {"to": "outsider", "message": "secret", "peer": "outsider"})
            assert not result.success and "room" in result.error, name
    finally:
        current_turn.reset(token)
    hub._solo = True
    assert "off the hub" in (await HubPlugin._handle_hub_msg_tool(hub, {})).error


@pytest.mark.asyncio
async def test_room_does_not_publish_file_notifications_or_write_shared_state():
    from kollabor_tui.turn_context import current_turn

    feed = Mock()
    feed.get_subscribers_for.return_value = []
    hub = SimpleNamespace(_change_feed=feed, _identity=SimpleNamespace(identity="one"), _scratchpad=Mock())
    token = current_turn.set({"request_ids": [FIRST]})
    try:
        for handler in (HubPlugin._handle_file_changed_tool, HubPlugin._handle_scratchpad_tool):
            result = await handler(hub, {"path": "example.txt", "content": "private"})
            assert not result.success and "room" in result.error
        feed.record_change.assert_not_called()
        hub._scratchpad.write.assert_not_called()
    finally:
        current_turn.reset(token)
    assert (await HubPlugin._handle_file_changed_tool(hub, {"path": "example.txt"})).success
    feed.record_change.assert_called_once_with("one", "example.txt", "edited")
    assert (await HubPlugin._handle_scratchpad_tool(hub, {"content": "direct"})).success
    hub._scratchpad.write.assert_called_once_with("direct")


@pytest.mark.asyncio
async def test_acp_socket_denies_hub_calls_only_during_room_turn():
    runner = SimpleNamespace(_active_context=SimpleNamespace(request_id=FIRST))
    call = AsyncMock(return_value="ok")
    hub = SimpleNamespace(
        _acp_hub_token="fixture",
        _acp_hub_generation=1,
        event_bus=SimpleNamespace(get_service=lambda name: SimpleNamespace(runner=runner)),
        _acp_tools=lambda: SimpleNamespace(call=call),
    )

    async def message():
        return await HubPlugin._handle_acp_hub_call(hub, token="fixture", generation=1, name="hub_msg", arguments={})

    assert "room" in (await message())["error"]
    call.assert_not_awaited()
    runner._active_context.request_id = "web-normal"
    assert await message() == {"result": "ok"}
    call.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("acp", [False, True])
async def test_real_provider_handoff_only_adds_peer_text_to_model_context(tmp_path, acp):
    from kollabor_engine.history_store import read_history_from_disk

    from kollabor.llm.acp_bridge import ACPAdmission
    from kollabor.llm.acp_orchestrator import ACPOrchestrator
    from kollabor.llm.queue_handoff import QueueHandoffContext

    state, llm, logger, uid = await _real_local_state(tmp_path)
    context = QueueHandoffContext(
        request_id=FIRST,
        conversation_uid=uid,
        conversation_revision=state.get_conversation_revision(),
        images=(),
        attempt_id="attempt-1",
        room_prompt="Quoted peer answer",
    )
    if acp:
        llm.profile_manager = SimpleNamespace(get_active_profile=lambda: SimpleNamespace(get_provider=lambda: "acp"))
        orchestrator = ACPOrchestrator(llm.event_bus)

        def admit(text, *, request_id, source, thread_id=None, origin=None, **kwargs):
            return ACPAdmission(
                request_id, source, thread_id, 3, 1, text, asyncio.get_running_loop().create_future(), origin or {}
            )

        runner = SimpleNamespace(generation=3, session_id="acp-session", binding=None, admit=Mock(side_effect=admit))
        orchestrator._runner = runner
        llm.event_bus.register_service("acp_orchestrator", orchestrator)
    try:
        await state.submit_queue_message("Compare", queue_handoff=context)
        assert context.provider_custody_id
        if acp:
            assert runner.admit.call_args.args[0] == "Quoted peer answer\n\n---\n\nCompare"
            orchestrator.admit(
                "Compare",
                request_id=FIRST,
                source="user",
                queue_handoff=context,
                prompt_context="locale hint",
                record=False,
                defer_completion=True,
            )
            assert runner.admit.call_args.args[0] == "locale hint\n\n---\n\nQuoted peer answer\n\n---\n\nCompare"
        else:
            item = llm.processing_queue.get_nowait()
            llm._pending_agent_hud.append("unrelated Hub note")
            processor = llm._queue_processor
            processor._execute_llm_turn = AsyncMock(return_value=None)
            processor._add_message_fn = Mock()
            await llm._process_message_batch([item])
            message = processor._add_message_fn.call_args.args[0]
            assert message.content == "Compare"
            assert message.metadata["injected_context"] == "Quoted peer answer"
            assert llm._pending_agent_hud == ["unrelated Hub note"]
        rows = read_history_from_disk(logger.conversations_dir, logger.session_id)
        assert "Compare" in str(rows)
        assert "Quoted peer answer" not in str(rows)
    finally:
        if acp:
            tasks = tuple(orchestrator._completion_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_queue_separates_room_from_direct_chat_in_both_directions(tmp_path):
    from kollabor_agent.queue_processor import QueueHandoffInput, TaggedInput, batch_request_ids

    _, llm, _, _ = await _real_local_state(tmp_path)
    processor = llm._queue_processor
    processor.is_processing = False
    batches = []

    async def record(messages):
        batches.append(batch_request_ids(messages))
        processor.turn_completed = True

    processor.processing_queue.put_nowait(TaggedInput("private", ("before",)))
    processor.processing_queue.put_nowait(
        QueueHandoffInput("room", (FIRST,), queue_request_id=FIRST, attempt_id="attempt-1", room_prompt="peer")
    )
    processor.processing_queue.put_nowait(TaggedInput("private", ("after",)))
    await processor._drain_queue(None, record, AsyncMock())
    assert batches == [("before",), (FIRST,), ("after",)]
