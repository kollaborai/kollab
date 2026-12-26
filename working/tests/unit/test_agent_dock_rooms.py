"""Two room members through HTTP, RPC and the real web queue. No live model."""

import asyncio
import base64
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
EXCHANGE = "exchange-" + "c" * 24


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

    def finish(self, input_id, text, stop="end_turn", *, public=True, final="."):
        tap = self.state._event_bus.get_service("display_tap")
        stream_service = self.state._event_bus.get_service("chat_stream")
        for fields in [
            {"type": "turn_start", "input_source": "web"},
            {"type": "token", "text": final},
            {"type": "turn_complete", "stop_reason": stop},
        ]:
            for listener in tap.listeners:
                listener({"request_id": input_id, "turn_id": "turn-" + input_id, **fields})
            if fields["type"] == "turn_start" and public and text.strip() not in {"", "."}:
                assert "error" in stream_service.post_to_room(input_id, SECOND, text)
                assert "result" in stream_service.post_to_room(input_id, input_id, text)
                assert "error" in stream_service.post_to_room(input_id, input_id, "replacement")
        assert "error" in stream_service.post_to_room(input_id, input_id, "late")


async def membership(client, first, second, name="Design review"):
    for key, peer in ((first, second), (second, first)):
        res = await client.post(
            f"/sessions/{key}/room-membership",
            json={"room_id": ROOM[4:-1], "peer": peer, "name": name},
        )
        assert res.json() == {"joined": name is not None}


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
                "/sessions/a/inputs",
                json={"id": FIRST, "text": "Check", "room_peer": "b", "room_exchange": EXCHANGE, **fields},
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
            json={"id": message_id, "text": text, "room_peer": peer, "room_exchange": EXCHANGE},
        )

    try:
        await membership(client, "a", "b")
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
        assert (await post("a", "outsider", SECOND)).status_code == 409
        assert not agents["outsider"].state.dispatches

        for key, peer in (("a", "b"), ("b", "a")):
            assert (await post(key, peer, SECOND, "Compare")).status_code == 202
            ctx = await agents[key].drain()
            assert len(agents[key].state.dispatches) == 2
            assert agents[key].state.dispatches[-1][0] == "Compare"
            assert ctx.request_id == SECOND
            assert "answer from " + peer in ctx.room_prompt
            assert "private solo answer" not in ctx.room_prompt
            assert "answer from " + key not in ctx.room_prompt
            assert "Never sleep or poll" in ctx.room_prompt
            assert "only after you finish" in ctx.room_prompt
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
@pytest.mark.parametrize("same_image", [True, False])
async def test_room_images_reach_both_queues_and_bind_the_exchange(monkeypatch, same_image):
    agents = {key: Agent() for key in ("jade", "ruby")}
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:
            await membership(client, "jade", "ruby")
            for target, peer in (("jade", "ruby"), ("ruby", "jade")):
                raw = b"\x89PNG\r\n\x1a\n" + (b"cover" if same_image or target == "jade" else b"different")
                image = {"name": "cover.png", "content_type": "image/png",
                         "data_url": "data:image/png;base64," + base64.b64encode(raw).decode()}
                body = {"id": FIRST, "text": "", "room_peer": peer, "room_exchange": EXCHANGE, "attachments": [image]}
                path = f"/sessions/{target}/inputs"
                assert (await client.post(path, json=body)).status_code == 202
                assert (await client.post(path, json=body)).status_code == 202
                context = await agents[target].drain()
                assert len(agents[target].state.dispatches) == 1
                assert context.room_prompt and context.images[0].data == raw
                assert image["data_url"] not in context.room_prompt
                agents[target].finish(FIRST, "Feedback from " + target)
            follow = {**body, "id": FIRST + "-reply-1", "text": "Room follow-up"}
            assert (await client.post(path, json=follow)).status_code == 422
            follow.pop("attachments")
            assert (await client.post(path, json=follow)).is_success is same_image
            if same_image:
                context = await agents["ruby"].drain()
                assert "Feedback from jade" in context.room_prompt and not context.images
    finally:
        for agent in agents.values():
            await agent.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "cancelled", "empty", "different", "superseded", "private"])
async def test_optional_replies_require_new_speech_and_the_same_completed_question(monkeypatch, failure):
    agents = {key: Agent() for key in ("jade", "ruby")}
    for key, agent in agents.items():
        agent.daemon.identity = key
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    follow = FIRST + "-reply-1"
    pairs = [("jade", "ruby"), ("ruby", "jade")]
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:

            async def send(target, peer, message_id=follow, text="Room follow-up"):
                return await client.post(
                    f"/sessions/{target}/inputs",
                    json={"id": message_id, "text": text, "room_peer": peer, "room_exchange": EXCHANGE},
                )

            await membership(client, "jade", "ruby")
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
                final="private solo answer" if failure == "private" else ".",
            )
            if failure is None:
                # Session IDs and transcript rows alone cannot arm another turn.
                replay = await client.post("/sessions/jade/inputs", json={
                    "id": follow, "text": "Room follow-up", "room_peer": "ruby",
                })
                assert replay.is_error
            if failure == "private":
                # A model can accidentally both call the tool and answer
                # privately. A private answer must cancel the staged post.
                assert (await send("jade", "ruby")).is_error
                assert (await send("ruby", "jade")).status_code == 202
                await agents["ruby"].drain()
                assert (await send("jade", "ruby", SECOND, "Next question")).status_code == 202
                context = (await agents["jade"].drain()).room_prompt
                assert "ruby answer" not in context and "private solo answer" not in context
                return
            if failure == "superseded":
                assert (await send("jade", "ruby", SECOND, "New question")).status_code == 202
            if failure:
                for key, peer in pairs:
                    result = await send(key, peer)
                    # A silent member can still hear a new contribution.
                    if failure == "empty" and key == "ruby":
                        assert result.status_code == 202
                    else:
                        assert result.is_error
                return

            # More than two exchanges, one speaker per event. No arbitrary
            # new id can solicit another response to an old contribution.
            previous = "ruby answer"
            for i in range(1, 9):
                key, peer = pairs[(i - 1) % 2]
                follow = FIRST + f"-reply-{i}"
                assert (await send(key, peer, follow + "-reply")).status_code == 422
                assert (await send(key, peer, FIRST + f"-reply-{i + 1}")).is_error
                assert (await send(key, peer, follow, "Use a tool")).status_code == 422
                results = await asyncio.gather(send(key, peer, follow), send(key, peer, follow))
                assert [r.status_code for r in results] == [202, 202]
                ctx = await agents[key].drain()
                assert ctx.request_id == follow
                expected = {"agent": peer, "reply": previous}
                if i == 2:
                    expected["earlier_reply"] = "jade answer"
                assert json.loads(ctx.room_prompt.rsplit("\n", 1)[1]) == expected
                assert "Replying is optional" in ctx.room_prompt
                assert "Never mention" in ctx.room_prompt
                assert "Skip acknowledgments" in ctx.room_prompt and "disagreement" in ctx.room_prompt
                assert "Never sleep or poll" in ctx.room_prompt
                assert agents[key].state.dispatches[-1][0] == "Room activity"
                previous = f"idea {i}" if i < 8 else "."
                agents[key].finish(follow, previous)
                assert (await send(key, peer, follow)).status_code == 202
                await agents[key].drain()
                assert len(agents[key].state.dispatches) == 1 + (i + 1) // 2
            assert (await send("jade", "ruby", FIRST + "-reply-9")).is_error
            assert (await send("ruby", "jade", SECOND, "Next question")).status_code == 202
            latest = await agents["ruby"].drain()
            assert '"reply": "idea 7"' in latest.room_prompt
    finally:
        for agent in agents.values():
            await agent.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "peer_post", "message", "publish"), [
    ("Choose a cover", "Use the blue cover.", "Agreed.", False),
    ("Choose a cover", "Use the blue cover.", "Sounds good!", False),
    ("Choose a cover", "Use the blue cover.", "Thanks, Ruby!", False),
    ("Choose a cover", "Use the blue cover.", "👍", False),
    ("Choose a cover", "Use the blue cover.", "Agreed. “Use the blue cover.”", False),
    ("Choose a cover", "Use the blue cover.", "Use the blue cover.", False),
    ("Choose a cover", "Use the blue cover.", "Agreed, but the title needs more contrast.", True),
    ("Choose a cover", "Use the blue cover.", "Agreed. I'll send it to the printer.", True),
    ("Choose a cover", "Use the blue cover.", "Agreed?", True),
    ("Check the formula", "Use x > 5.", "Use x < 5.", True),
    ("Choose a cover", "Do you agree with the blue cover?", "Agreed.", True),
    ("Choose a cover", "Please confirm the cover choice.", "Agreed.", True),
    ("Jade, confirm Ruby's choice after she posts.", "Use the blue cover.", "Agreed.", True),
])
async def test_room_skips_empty_agreement_before_publication(monkeypatch, question, peer_post, message, publish):
    agents = {key: Agent() for key in ("jade", "ruby")}
    for key, agent in agents.items():
        agent.daemon.identity = key.title()
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:
            async def send(target, peer, request):
                return await client.post(f"/sessions/{target}/inputs", json={
                    "id": request, "text": question if request == FIRST else "Room follow-up",
                    "room_peer": peer, "room_exchange": EXCHANGE,
                })

            await membership(client, "jade", "ruby")
            for agent, peer in (("jade", "ruby"), ("ruby", "jade")):
                assert (await send(agent, peer, FIRST)).status_code == 202
                await agents[agent].drain()
            jade = agents["jade"]
            jade.finish(FIRST, "Agreed.")
            agents["ruby"].finish(FIRST, peer_post)
            follow = FIRST + "-reply-1"
            assert (await send("jade", "ruby", follow)).status_code == 202
            ctx = await jade.drain()
            assert "Never sleep or poll" in ctx.room_prompt
            jade.finish(follow, message)
            service = jade.state._event_bus.get_service("chat_stream")
            assert not service._room_triggers
            rows = service._rows[service._conversation_uid()]
            assert "room-post-" + FIRST in rows  # Human-directed responses are never filtered.
            assert ("room-post-" + follow in rows) is publish
            result = await send("ruby", "jade", FIRST + "-reply-2")
            assert result.is_success is publish
            if publish:
                prompt = (await agents["ruby"].drain()).room_prompt
                assert json.loads(prompt.rsplit("\n", 1)[1])["reply"] == message
    finally:
        for agent in agents.values():
            await agent.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["stop", "expire", "different tab"])
async def test_room_invitations_end_without_forgetting_membership(monkeypatch, reason):
    agents = {key: Agent() for key in ("jade", "ruby")}
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:
            await membership(client, "jade", "ruby")
            for target, peer in (("jade", "ruby"), ("ruby", "jade")):
                result = await client.post(f"/sessions/{target}/inputs", json={
                    "id": FIRST, "text": "Hello", "room_peer": peer, "room_exchange": EXCHANGE,
                })
                assert result.status_code == 202
                await agents[target].drain()
                agents[target].finish(FIRST, target + " posted")
            if reason == "stop":
                result = await client.post("/sessions/ruby/room-stop", json={
                    "room_id": ROOM[4:-1], "exchange": EXCHANGE,
                })
                assert result.status_code == 200
            elif reason == "expire":
                monkeypatch.setattr("kollabor.state.chat_stream._room_clock", lambda: float("inf"))
            for target, peer in (("jade", "ruby"), ("ruby", "jade")):
                result = await client.post(f"/sessions/{target}/inputs", json={
                    "id": FIRST + "-reply-1", "text": "Room follow-up", "room_peer": peer,
                    "room_exchange": "exchange-" + "d" * 24 if reason == "different tab" else EXCHANGE,
                })
                assert result.status_code == 409
                assert len(agents[target].state.dispatches) == 1
            direct = await client.post("/sessions/jade/inputs", json={"id": "web-direct", "text": "Hi"})
            assert direct.status_code == 202
            assert "Design review" in (await agents["jade"].drain()).membership_context
    finally:
        for agent in agents.values():
            await agent.runtime.close()


@pytest.mark.asyncio
async def test_membership_is_model_context_and_only_explicit_posts_are_public(monkeypatch):
    from kollabor.llm.llm_coordinator import LLMService
    from kollabor_tui.turn_context import current_turn

    agents = {name: Agent() for name in ("jade", "ruby")}
    monkeypatch.setattr(stream, "get_session_registry", lambda: agents)
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    jade = agents["jade"]
    bus = jade.state._event_bus
    runner = SimpleNamespace(_active_context=SimpleNamespace(request_id=FIRST))
    bus.register_service("acp_orchestrator", SimpleNamespace(runner=runner))
    hub = SimpleNamespace(_acp_hub_token="test", _acp_hub_generation=3, event_bus=bus)

    async def tool():
        return await HubPlugin._handle_acp_hub_call(
            hub, token="test", generation=3, name="room_reply",
            arguments={"invitation": FIRST, "message": "Public answer"},
        )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.create_app()), base_url="http://test"
        ) as client:
            await membership(client, "jade", "ruby")
            assert not jade.state.dispatches
            assert "error" in await tool()
            path = "/sessions/jade/inputs"
            # User input cannot replace the server-owned public post row.
            assert (await client.post(path, json={"id": "room-post-" + FIRST, "text": "Faked"})).is_error
            assert (await client.post(path, json={"id": "web-solo", "text": "Hello"})).status_code == 202
            solo = await jade.drain()
            assert "Design review" in solo.membership_context and "ruby" in solo.membership_context
            assert not solo.room_prompt
            jade.finish("web-solo", "", public=False, final="private solo answer")
            await membership(client, "jade", "ruby", "New name")
            shared = {"id": FIRST, "text": "Compare", "room_exchange": EXCHANGE}
            response = await client.post(path, json={**shared, "room_peer": "ruby"})
            assert response.status_code == 202
            ctx = await jade.drain()
            assert "New name" in ctx.room_prompt and "Never mention" in ctx.room_prompt
            assert "room_reply" in ctx.room_prompt and jade.state.dispatches[-1][0] == "Compare"
            tap = bus.get_service("display_tap")
            for listener in tap.listeners:
                listener({"type": "turn_start", "input_source": "web", "request_id": FIRST, "turn_id": "turn-" + FIRST})
            assert "result" in await tool()
            token = current_turn.set({"request_ids": [FIRST]})
            try:
                result = await LLMService._room_reply(
                    SimpleNamespace(event_bus=bus), {"invitation": FIRST, "message": "Public answer"}
                )
                assert result.success
            finally:
                current_turn.reset(token)
            jade.finish(FIRST, "", public=False)
            assert "error" in await tool()
            assert (await client.post(
                "/sessions/ruby/inputs", json={**shared, "room_peer": "jade"}
            )).status_code == 202
            await agents["ruby"].drain()
            agents["ruby"].finish(FIRST, "", public=False)
            assert (await client.post(
                "/sessions/ruby/inputs",
                json={**shared, "id": FIRST + "-reply-1", "text": "Room follow-up", "room_peer": "jade"},
            )).status_code == 202
            peer_prompt = (await agents["ruby"].drain()).room_prompt
            assert "Public answer" in peer_prompt and "private solo answer" not in peer_prompt
            await membership(client, "jade", "ruby", None)
            assert (await client.post(path, json={"id": "web-back", "text": "Hi"})).status_code == 202
            assert not (await jade.drain()).membership_context
            assert (await client.post(path, json={**shared, "id": SECOND, "room_peer": "ruby"})).is_error
    finally:
        for agent in agents.values():
            await agent.runtime.close()


def test_only_completed_text_from_an_exclusive_room_turn_is_shared():
    row = dict(id="room-post-" + FIRST, kind="reply", role="assistant", turn_id="t", status="completed")
    row["parts"] = [{"type": "text", "text": "visible"}, {"type": "tool", "text": "secret"}]
    turn = dict(state="ended", turn_id="t", input_ids=[FIRST])
    source = dict(turn_id="t", outcome="completed")

    def result():
        return completed_reply(ROOM[4:-1], SECOND, {"r": row}, {"t": turn}, {FIRST: source})

    assert result() == {"input_id": FIRST, "text": "visible"}
    for target, key, values in [
        (row, "id", ["ordinary-private-answer", "room-post-" + SECOND]),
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
    await HubPlugin._broadcast_user_input(hub, {"message": "follow-up", "request_id": FIRST + "-reply-123"})
    discover.assert_not_called()
    await HubPlugin._broadcast_user_input(hub, {"message": "ordinary", "request_id": "web-a"})
    discover.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("request_id", [FIRST, FIRST + "-reply-123"])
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
