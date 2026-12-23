"""Exercise structured goal input across the real daemon command boundary."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from kollabor.commands.executor import SlashCommandExecutor
from kollabor.commands.parser import SlashCommandParser
from kollabor.commands.registry import SlashCommandRegistry
from kollabor.commands.system_commands.handlers.goal import GoalCommandHandler
from kollabor.goals.service import GoalService
from kollabor.state.goal_store import GoalStore
from kollabor.state.local import LocalStateService
from kollabor_events.models import EventType


@pytest.fixture
def boundary(tmp_path):
    store = GoalStore(tmp_path / "goals.db")
    service = GoalService(store, daemon_id="test")
    profile = SimpleNamespace(name="native", provider="openai")
    profile.get_provider = lambda: profile.provider
    manager = SimpleNamespace(get_active_profile=lambda: profile)
    tasks, events, history = [], [], []
    identity = {"uid": "conversation-a"}

    class Bus:
        def __init__(self):
            self.services = {}
            self.hooks = []
            self.switch_on = None
            self.block_on = None
            self.reached = asyncio.Event()
            self.release = asyncio.Event()

        def get_service(self, name):
            return self.services.get(name)

        async def emit_with_hooks(self, event_type, data, source):
            self.hooks.append((event_type, data))
            if event_type == self.switch_on:
                identity["uid"] = "conversation-b"
            if event_type == self.block_on:
                self.reached.set()
                await self.release.wait()
            await asyncio.sleep(0)
            return data

    bus = Bus()
    llm = SimpleNamespace(
        profile_manager=manager,
        is_processing=False,
        supports_image_input=lambda: True,
        submit_human_input=AsyncMock(),
        _add_conversation_message=lambda *args, **kw: history.append((args, kw)),
    )

    def start(coro, *, name=None):
        task = asyncio.create_task(coro, name=name)
        tasks.append(task)
        return task

    llm.create_background_task = start
    state = LocalStateService(llm, manager, event_bus=bus)
    state.get_conversation_uid = lambda: identity["uid"]
    registry = SlashCommandRegistry()
    handler = GoalCommandHandler(registry, bus)
    handler.register_commands()
    driver = SimpleNamespace(schedule=Mock())
    bus.services.update(
        goal_service=service,
        llm_service=llm,
        state_service=state,
        goal_driver=driver,
        slash_parser=SlashCommandParser(),
        command_registry=registry,
        command_executor=SlashCommandExecutor(registry),
        display_tap=SimpleNamespace(publish=lambda event: events.append(event)),
    )
    boundary = SimpleNamespace(
        store=store,
        service=service,
        profile=profile,
        state=state,
        llm=llm,
        tasks=tasks,
        events=events,
        history=history,
        bus=bus,
        identity=identity,
    )
    yield boundary
    boundary.store.close()
    if boundary.store is not store:
        store.close()


def message(text, raw=b"image-A", kind="image"):
    url = "data:image/png;base64," + base64.b64encode(raw).decode()
    image = {"type": "image", "image": url} if kind == "image" else {"type": "image_url", "image_url": {"url": url}}
    return [{"type": "text", "text": text}, image]


async def finish(boundary):
    if boundary.tasks:
        await asyncio.gather(*boundary.tasks, return_exceptions=True)
        boundary.tasks.clear()
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_overlapping_requests_keep_own_images_and_recover_loser(boundary):
    first = await boundary.state.send_message(message("/goal inspect A", b"A"))
    second = await boundary.state.send_message(message("/goal inspect B", b"B"))
    assert first["accepted"] and not second["accepted"]
    pending = boundary.service.pending_attachment_requests("conversation-a")
    assert len(pending) == 2
    await finish(boundary)
    goal = boundary.store.get_active("conversation-a")
    assert goal is not None, (boundary.events, boundary.history, boundary.bus.hooks)
    assert goal.objective == "inspect A"
    assert boundary.service.load_attachment(goal.attachment_refs[0]) == b"A"
    remaining = boundary.service.pending_attachment_requests("conversation-a")
    assert len(remaining) == 1 and "inspect B" in remaining[0]["command_preview"]
    assert remaining[0]["request_id"] in second["reason"]
    boundary.llm.submit_human_input.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_image_request_does_not_attach_to_later_text_goal(boundary):
    assert (await boundary.state.send_message(message("/goal --invalid inspect", b"private")))["accepted"]
    await finish(boundary)
    retained = boundary.service.pending_attachment_requests("conversation-a")
    assert len(retained) == 1
    assert (await boundary.state.send_message("/goal write a poem"))["accepted"]
    await finish(boundary)
    goal = boundary.store.get_active("conversation-a")
    assert goal.objective == "write a poem" and goal.attachment_refs == []
    assert boundary.service.pending_attachment_requests("conversation-a") == retained


@pytest.mark.asyncio
async def test_changed_conversation_before_dispatch_cannot_move_images(boundary):
    assert (await boundary.state.send_message(message("/goal secret A", b"A")))["accepted"]
    boundary.identity["uid"] = "conversation-b"
    await finish(boundary)
    assert boundary.store.get_active("conversation-a") is None
    assert boundary.store.get_active("conversation-b") is None
    assert boundary.service.pending_attachment_requests("conversation-a")
    assert not boundary.service.pending_attachment_requests("conversation-b")
    assert "secret A" not in repr(boundary.events) + repr(boundary.history) + repr(boundary.bus.hooks)


@pytest.mark.asyncio
async def test_changed_conversation_after_handler_suppresses_sensitive_output(boundary):
    boundary.service.stage_attachment_request("conversation-a", "/goal private-preview", [{"ref": "secret-ref"}])
    boundary.bus.switch_on = EventType.SLASH_COMMAND_COMPLETE
    assert (await boundary.state.send_message("/goal requests"))["accepted"]
    await finish(boundary)
    combined = repr(boundary.events) + repr(boundary.history) + repr(boundary.bus.hooks)
    assert "private-preview" not in combined and "secret-ref" not in combined
    assert boundary.history == []
    assert not any(event.get("type") in ("error", "turn_complete") for event in boundary.events)


@pytest.mark.asyncio
async def test_goal_hook_output_keeps_a_safe_attached_terminal_notice(boundary):
    boundary.service.stage_attachment_request("conversation-a", "/goal private-preview", [{"ref": "secret-ref"}])
    assert (await boundary.state.send_message("/goal requests"))["accepted"]
    await finish(boundary)
    notices = [data["message"] for kind, data in boundary.bus.hooks if kind == EventType.COMMAND_OUTPUT_DISPLAY]
    assert notices == ["Goal command completed; see the requesting client for details."]
    assert "private-preview" not in repr(notices) and "secret-ref" not in repr(notices)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["/goal", "/goal clear", "/goal\tshow", "/goals\nresume"])
async def test_control_with_image_is_refused_and_retained(boundary, text):
    existing = boundary.service.create_goal("conversation-a", "existing", "/repo")
    response = await boundary.state.send_message(message(text))
    assert not response["accepted"] and "/goal retry" in response["reason"]
    assert boundary.store.get(existing.goal_id).status == "active"
    assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
    boundary.llm.submit_human_input.assert_not_awaited()


@pytest.mark.asyncio
async def test_image_url_and_authored_text_exclude_placeholder(boundary):
    response = await boundary.state.send_message(message("/goal inspect", b"url-image", kind="image_url"))
    assert response["accepted"]
    await finish(boundary)
    goal = boundary.store.get_active("conversation-a")
    assert goal is not None, (boundary.events, boundary.history, boundary.bus.hooks)
    assert goal.objective == "inspect"
    assert boundary.service.load_attachment(goal.attachment_refs[0]) == b"url-image"


@pytest.mark.asyncio
@pytest.mark.parametrize("text_type,image_type", [("TEXT", "IMAGE"), (" text ", " image ")])
async def test_goal_parts_use_normalizer_case_rules(boundary, text_type, image_type):
    content = message("/goal inspect case", b"case-image")
    content[0]["type"] = text_type
    content[1]["type"] = image_type
    result = await boundary.state.send_message(content)
    assert result["accepted"]
    await finish(boundary)
    goal = boundary.store.get_active("conversation-a")
    assert goal.objective == "inspect case"
    assert boundary.service.load_attachment(goal.attachment_refs[0]) == b"case-image"
    boundary.llm.submit_human_input.assert_not_awaited()


@pytest.mark.asyncio
async def test_busy_image_goal_is_preserved_and_not_sent_to_chat(boundary):
    boundary.llm.is_processing = True
    response = await boundary.state.send_message(message("/goal inspect busy"))
    assert not response["accepted"] and "/goal retry" in response["reason"]
    assert boundary.service.pending_attachment_requests("conversation-a")
    assert boundary.tasks == []
    boundary.llm.submit_human_input.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_promotion_refuses_entire_set_without_leaking_bytes(boundary, caplog):
    body = message("/goal inspect", b"VALID")
    body.append({"type": "image", "image": "data:image/png;base64,PRIVATE-invalid"})
    response = await boundary.state.send_message(body)
    assert not response["accepted"]
    assert not boundary.service.pending_attachment_requests("conversation-a")
    assert boundary.store.get_active("conversation-a") is None
    assert "PRIVATE-invalid" not in caplog.text + repr(response) + repr(boundary.events)


@pytest.mark.asyncio
async def test_cancelled_before_dispatch_remains_recoverable(boundary):
    response = await boundary.state.send_message(message("/goal inspect cancelled"))
    assert response["accepted"]
    boundary.tasks[0].cancel()
    await finish(boundary)
    pending = boundary.service.pending_attachment_requests("conversation-a")
    assert len(pending) == 1 and "cancelled" in pending[0]["command_preview"]
    boundary.store.close()
    boundary.store = GoalStore(boundary.store.db_path)
    assert boundary.store.pending_attachment_requests("conversation-a")[0]["request_id"] == pending[0]["request_id"]


@pytest.mark.usefixtures("no_unclosed_resources")
@pytest.mark.asyncio
async def test_cancelled_after_commit_returns_same_receipt_on_retry(boundary):
    boundary.bus.block_on = EventType.SLASH_COMMAND_COMPLETE
    response = await boundary.state.send_message(message("/goal inspect committed"))
    assert response["accepted"]
    request_id = boundary.service.pending_attachment_requests("conversation-a")[0]["request_id"]
    await asyncio.wait_for(boundary.bus.reached.wait(), 2)
    goal = boundary.store.get_active("conversation-a")
    assert goal is not None
    boundary.tasks[0].cancel()
    await finish(boundary)
    boundary.bus.block_on = None
    boundary.profile.provider = "acp"
    receipt = await boundary.state.send_message(f"/goal retry {request_id}")
    assert receipt["accepted"]
    await finish(boundary)
    assert any("already created" in str(event.get("text", "")) for event in boundary.events)
    assert boundary.store.get_active("conversation-a").goal_id == goal.goal_id


@pytest.mark.asyncio
async def test_overlapping_structured_goals_cross_real_attach_rpc(boundary, monkeypatch, caplog):
    import contextlib
    import json
    import tempfile
    from pathlib import Path

    from kollabor.state.handlers import register_state_handlers
    from kollabor_config import local_ipc
    from kollabor_rpc import RpcServer
    from kollabor_tui.display_tap import DisplayTap
    from plugins.hub.messenger import AgentSocketServer

    caplog.set_level("DEBUG")
    with tempfile.TemporaryDirectory(prefix="goal-rpc-") as socket_dir:
        monkeypatch.setattr("plugins.hub.messenger.get_socket_dir", lambda: Path(socket_dir))
        rpc = RpcServer()
        register_state_handlers(rpc, boundary.state)
        tap = DisplayTap(history_size=10)
        boundary.bus.services["display_tap"] = tap
        server = AgentSocketServer(agent_id="goal-rpc", on_message=None, socket_name="goal")
        server._display_tap = tap
        server._rpc_server = rpc
        reader, writer = await local_ipc.connect(await server.start())

        async def send(frame):
            writer.write((json.dumps(frame) + "\n").encode())
            await writer.drain()

        async def reply(request_id):
            while True:
                frame = json.loads((await asyncio.wait_for(reader.readline(), 3)).decode())
                if frame.get("action") == "rpc_reply" and frame.get("request_id") == request_id:
                    return frame["result"]

        try:
            await send({"action": "attach", "mode": "interactive", "client_id": "engine"})
            boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
            await send(
                {
                    "action": "rpc_request",
                    "request_id": "first",
                    "method": "state.send_message",
                    "params": {
                        "message": message("/goal inspect A", b"wire-A"),
                        "private_goal_reply": True,
                        "goal_conversation_uid": "conversation-a",
                    },
                }
            )
            assert (await reply("first"))["accepted"]
            await asyncio.wait_for(boundary.bus.reached.wait(), 2)
            await send(
                {
                    "action": "rpc_request",
                    "request_id": "second",
                    "method": "state.send_message",
                    "params": {
                        "message": message("/goal inspect B", b"wire-B"),
                        "private_goal_reply": True,
                        "goal_conversation_uid": "conversation-a",
                    },
                }
            )
            refused = await reply("second")
            assert not refused["accepted"] and "/goal retry" in refused["reason"]
            boundary.bus.release.set()
            await finish(boundary)
            goal = boundary.store.get_active("conversation-a")
            assert goal.objective == "inspect A"
            assert boundary.service.load_attachment(goal.attachment_refs[0]) == b"wire-A"
            assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
            assert base64.b64encode(b"wire-A").decode() not in caplog.text + repr(tap.get_snapshot())
            assert goal.attachment_refs[0]["ref"] not in caplog.text + repr(tap.get_snapshot())
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            await server.stop()


@pytest.mark.asyncio
async def test_private_overlapping_goal_replies_do_not_enter_shared_tap(boundary):
    boundary.service.stage_attachment_request("conversation-a", "/goal private-preview-B", [{"ref": "private-ref-B"}])
    reached, release = asyncio.Event(), asyncio.Event()
    emit = boundary.bus.emit_with_hooks
    seen = 0

    async def hold_first_detection(event_type, data, source):
        nonlocal seen
        if event_type == EventType.SLASH_COMMAND_DETECTED:
            seen += 1
            if seen == 1:
                reached.set()
                await release.wait()
        return await emit(event_type, data, source)

    boundary.bus.emit_with_hooks = hold_first_detection
    first = await boundary.state.send_message(
        "/goal inspect A", private_goal_reply=True, goal_conversation_uid="conversation-a"
    )
    await asyncio.wait_for(reached.wait(), 2)
    second = await boundary.state.send_message(
        "/goal pending", private_goal_reply=True, goal_conversation_uid="conversation-a"
    )
    await asyncio.wait_for(boundary.tasks[1], 2)
    mailbox = boundary.state._goal_reply_mailbox
    assert mailbox.poll(first["goal_reply_id"], "conversation-a")["status"] == "pending"
    assert "private-preview-B" in mailbox.poll(second["goal_reply_id"], "conversation-a")["message"]
    assert "private-preview-B" not in repr(boundary.events) + repr(boundary.bus.hooks)
    assert not any(event.get("type") in ("token", "turn_complete") for event in boundary.events)
    release.set()
    await finish(boundary)
    assert "inspect A" in mailbox.poll(first["goal_reply_id"], "conversation-a")["message"]
    assert all(kwargs.get("publish_user_event") is False for (args, kwargs) in boundary.history if args[0] == "user")


@pytest.mark.asyncio
async def test_private_goal_conversation_change_returns_safe_terminal_reply(boundary):
    boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
    result = await boundary.state.send_message(
        "/goal secret A", private_goal_reply=True, goal_conversation_uid="conversation-a"
    )
    await asyncio.wait_for(boundary.bus.reached.wait(), 2)
    boundary.identity["uid"] = "conversation-b"
    boundary.bus.release.set()
    await finish(boundary)
    reply = boundary.state._goal_reply_mailbox.poll(result["goal_reply_id"], "conversation-b")
    assert reply["status"] == "complete" and not reply["success"]
    assert "secret A" not in repr(reply) + repr(boundary.events) + repr(boundary.bus.hooks)


@pytest.mark.asyncio
async def test_private_goal_reply_crosses_real_daemon_rpc(boundary):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    server = RpcServer()
    register_state_handlers(server, boundary.state)

    async def call(request_id, method, params):
        return await server.handle_wire(
            {"action": "rpc_request", "request_id": request_id, "method": method, "params": params}
        )

    capability = await call("cap", "state.goal_reply_capabilities", {})
    assert capability["result"]["private_goal_reply"] is True
    sent = await call(
        "send",
        "state.send_message",
        {"message": "/goal show", "private_goal_reply": True, "goal_conversation_uid": "conversation-a"},
    )
    reply_id = sent["result"]["goal_reply_id"]
    await finish(boundary)
    reply = await call("poll", "state.poll_goal_reply", {"reply_id": reply_id})
    assert reply["result"]["status"] == "complete" and "no active goal" in reply["result"]["message"]
    assert not any(event.get("type") in ("token", "turn_complete") for event in boundary.events)
    boundary.identity["uid"] = "conversation-b"
    foreign = await call("poll-other", "state.poll_goal_reply", {"reply_id": reply_id})
    assert "no active goal" not in repr(foreign)


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["/goal show", message("/GOALS\tpending")])
async def test_old_rpc_client_cannot_broadcast_an_unowned_goal_reply(boundary, content):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    server = RpcServer()
    register_state_handlers(server, boundary.state)
    response = await server.handle_wire(
        {
            "action": "rpc_request",
            "request_id": "old-client",
            "method": "state.send_message",
            "params": {"message": content},
        }
    )
    assert not response["result"]["accepted"]
    assert "update" in response["result"]["reason"]
    assert not boundary.events and not boundary.tasks
    assert not boundary.service.pending_attachment_requests("conversation-a")


@pytest.mark.asyncio
async def test_private_goal_interleaving_through_local_ipc_and_both_web_transports(boundary, monkeypatch):
    import contextlib
    import json
    import tempfile
    from pathlib import Path

    from kollabor_engine.routes import messages
    from kollabor_engine.session import EngineSession

    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_config import local_ipc
    from kollabor_rpc import RpcClient, RpcServer
    from kollabor_tui.display_tap import DisplayTap
    from plugins.hub.messenger import AgentSocketServer

    boundary.service.stage_attachment_request("conversation-a", "/goal private-B", [{"ref": "secret-ref-B"}])
    reached, release = asyncio.Event(), asyncio.Event()
    emit = boundary.bus.emit_with_hooks
    seen = 0

    async def hold_first_detection(event_type, data, source):
        nonlocal seen
        if event_type == EventType.SLASH_COMMAND_DETECTED:
            seen += 1
            if seen == 1:
                reached.set()
                await release.wait()
        return await emit(event_type, data, source)

    boundary.bus.emit_with_hooks = hold_first_detection

    with tempfile.TemporaryDirectory(prefix="goal-reply-rpc-") as socket_dir:
        monkeypatch.setattr("plugins.hub.messenger.get_socket_dir", lambda: Path(socket_dir))
        rpc = RpcServer()
        register_state_handlers(rpc, boundary.state)
        tap = DisplayTap(history_size=50)
        boundary.bus.services["display_tap"] = tap
        server = AgentSocketServer(agent_id="goal-reply", on_message=None, socket_name="goal")
        server._display_tap, server._rpc_server = tap, rpc
        reader, writer = await local_ipc.connect(await server.start())
        client = RpcClient(writer)
        seen_events = []
        writer.write((json.dumps({"action": "attach", "mode": "interactive", "client_id": "engine"}) + "\n").encode())
        await writer.drain()

        async def read():
            while data := await reader.readline():
                frame = json.loads(data.decode())
                if frame.get("action") == "rpc_reply":
                    client.on_reply(frame)
                else:
                    seen_events.append(frame)

        reader_task = asyncio.create_task(read())

        class Session:
            session_id = "goal-session"
            alive = True
            send_message = EngineSession.send_message
            poll_goal_reply = EngineSession.poll_goal_reply

            def __init__(self):
                self.state = RemoteStateService(client)
                self.daemon = SimpleNamespace(rpc=client)
                self.subscribers = []

            def subscribe(self):
                queue = asyncio.Queue()
                self.subscribers.append(queue)
                return queue

            def unsubscribe(self, queue):
                self.subscribers.remove(queue)

            async def refresh_history(self):
                return []

        session = Session()
        monkeypatch.setattr(messages, "get_session_registry", lambda: SimpleNamespace(get=lambda _id: session))

        async def collect(response):
            return [part async for part in response.body_iterator]

        try:
            legacy = await messages.send_message(
                session.session_id,
                messages.MessageRequest(content="/goal inspect A", conversation_uid="conversation-a"),
            )
            first = asyncio.create_task(collect(legacy))
            await asyncio.wait_for(reached.wait(), 2)
            for queue in session.subscribers:
                queue.put_nowait({"type": "token", "text": "foreign ordinary turn"})
                queue.put_nowait({"type": "turn_complete"})
            assistant = await messages.assistant_transport(
                session.session_id,
                messages.AssistantRequest(
                    commands=[{"type": "add-message", "content": "/goal pending"}],
                    state={"messages": [], "conversationUid": "conversation-a"},
                ),
            )
            second = await asyncio.wait_for(collect(assistant), 4)
            assert "private-B" in repr(second) and "foreign ordinary turn" not in repr(second)
            assert not first.done()
            release.set()
            first_result = await asyncio.wait_for(first, 4)
            assert "inspect A" in repr(first_result) and "private-B" not in repr(first_result)
            assert "private-B" not in repr(tap.get_snapshot()) + repr(seen_events)
            assert not session.subscribers
            # Both HTTP adapters bind the goal to the conversation shown by
            # the caller, before image staging or command execution.
            boundary.identity["uid"] = "conversation-b"
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as stale:
                await messages.send_message(
                    session.session_id,
                    messages.MessageRequest(content="/goal pending", conversation_uid="conversation-a"),
                )
            assert stale.value.status_code == 400 and "refresh" in str(stale.value.detail)
            stale_assistant = await messages.assistant_transport(
                session.session_id,
                messages.AssistantRequest(
                    commands=[{"type": "add-message", "content": "/goal pending"}],
                    state={"messages": [], "conversationUid": "conversation-a"},
                ),
            )
            stale_wire = await asyncio.wait_for(collect(stale_assistant), 4)
            assert "refresh" in repr(stale_wire) and "private-B" not in repr(stale_wire)
        finally:
            release.set()
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            reader_task.cancel()
            await asyncio.gather(reader_task, return_exceptions=True)
            await server.stop()


@pytest.mark.asyncio
async def test_goal_cancel_before_send_fences_admission(boundary):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    server = RpcServer()
    register_state_handlers(server, boundary.state)

    async def call(request_id, method, params):
        return await server.handle_wire(
            {"action": "rpc_request", "request_id": request_id, "method": method, "params": params}
        )

    reply_id = "goal-" + "a" * 32
    cancelled = await call("cancel", "state.cancel_goal_reply", {"reply_id": reply_id})
    assert cancelled["result"]["cancelled"] and cancelled["result"]["queued"]
    sent = await call(
        "send",
        "state.send_message",
        {
            "message": message("/goal inspect"),
            "private_goal_reply": True,
            "goal_conversation_uid": "conversation-a",
            "private_goal_reply_id": reply_id,
        },
    )
    assert not sent["result"]["accepted"] and "cancelled" in sent["result"]["reason"]
    assert boundary.service.pending_attachment_requests("conversation-a") == []
    assert boundary.tasks == []


@pytest.mark.asyncio
async def test_cancel_private_goal_does_not_cancel_unrelated_model_turn(boundary):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    boundary.llm.is_processing = True
    boundary.llm.cancel_current_request = Mock()
    boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
    server = RpcServer()
    register_state_handlers(server, boundary.state)

    async def call(request_id, method, params):
        return await server.handle_wire(
            {"action": "rpc_request", "request_id": request_id, "method": method, "params": params}
        )

    reply_id = "goal-" + "b" * 32
    sent = await call(
        "send",
        "state.send_message",
        {
            "message": "/goal show",
            "private_goal_reply": True,
            "goal_conversation_uid": "conversation-a",
            "private_goal_reply_id": reply_id,
        },
    )
    assert sent["result"]["accepted"]
    await asyncio.wait_for(boundary.bus.reached.wait(), 2)
    cancelled = await call("cancel", "state.cancel_goal_reply", {"reply_id": reply_id})
    assert cancelled["result"]["cancelled"]
    await finish(boundary)
    reply = await call("poll", "state.poll_goal_reply", {"reply_id": reply_id})
    assert reply["result"]["status"] == "complete" and "cancelled" in reply["result"]["message"]
    boundary.llm.cancel_current_request.assert_not_called()
    assert not any(event.get("type") in ("token", "turn_complete") for event in boundary.events)


@pytest.mark.asyncio
async def test_private_goal_refuses_a_changed_or_unknown_conversation_before_staging(boundary):
    content = message("/goal inspect private", b"private-image")
    old = await boundary.state.send_message(content, private_goal_reply=True, goal_conversation_uid="conversation-b")
    missing = await boundary.state.send_message(content, private_goal_reply=True)
    assert not old["accepted"] and not missing["accepted"]
    assert "refresh" in old["reason"] and "refresh" in missing["reason"]
    assert not boundary.service.pending_attachment_requests("conversation-a") and not boundary.tasks


@pytest.mark.asyncio
async def test_conversation_snapshot_refuses_tail_across_identical_histories(boundary):
    boundary.llm.conversation_history = [
        SimpleNamespace(role="user", content="same text", timestamp="", metadata={}, thinking=None)
    ]
    first = await boundary.state.get_conversation()
    assert first.metadata["conversation_uid"] == "conversation-a"
    boundary.identity["uid"] = "conversation-b"
    second = await boundary.state.get_conversation(
        since=1, anchor=first.anchor, expected_conversation_uid="conversation-a"
    )
    assert second.metadata["conversation_uid"] == "conversation-b"
    assert second.since is None


@pytest.mark.asyncio
async def test_same_image_submission_replays_one_pending_request_and_committed_receipt(boundary):
    content = message("/goal inspect replay", b"replay-A")
    first = await boundary.state.send_message(content, request_id="client-request-1")
    replay = await boundary.state.send_message(content, request_id="client-request-1")
    assert first["accepted"] and replay["accepted"] and replay["completed"]
    pending = boundary.service.pending_attachment_requests("conversation-a")
    assert len(pending) == 1 and replay["request_id"] == pending[0]["request_id"]
    assert first["goal_request_id"] == replay["goal_request_id"] == pending[0]["request_id"]
    assert len(boundary.tasks) == 1
    await finish(boundary)
    goal = boundary.store.get_active("conversation-a")
    receipt = await boundary.state.send_message(content, request_id="client-request-1")
    assert receipt["accepted"] and receipt["completed"] and receipt["goal_id"] == goal.goal_id
    assert receipt["request_id"] == pending[0]["request_id"]
    assert len(boundary.tasks) == 0
    assert boundary.service.load_attachment(goal.attachment_refs[0]) == b"replay-A"


@pytest.mark.asyncio
async def test_client_request_key_reuse_conflicts_without_promotion_or_cross_session_leaks(boundary):
    content = message("/goal inspect A", b"original-A")
    first = await boundary.state.send_message(content, request_id="client-conflict")
    assert first["accepted"]
    pending = boundary.service.pending_attachment_requests("conversation-a")
    collision = await boundary.state.send_message(message("/goal inspect A", b"other-B"), request_id="client-conflict")
    assert not collision["accepted"] and "conflict" in collision["reason"].lower()
    assert "original-A" not in repr(collision) and pending[0]["request_id"] not in repr(collision)
    import hashlib

    assert not list((boundary.store.db_path.parent / "artifacts").glob(hashlib.sha256(b"other-B").hexdigest() + "*"))
    boundary.identity["uid"] = "conversation-b"
    foreign = await boundary.state.send_message(content, request_id="client-conflict")
    assert not foreign["accepted"] and "conflict" in foreign["reason"].lower()
    assert pending[0]["request_id"] not in repr(foreign)
    assert not boundary.service.pending_attachment_requests("conversation-b")
    await finish(boundary)


@pytest.mark.asyncio
async def test_replayed_key_detects_changed_command_image_order_and_image_count(boundary):
    content = message("/goal inspect original", b"first") + message("", b"second")[1:]
    assert (await boundary.state.send_message(content, request_id="variants"))["accepted"]
    changed_text = message("/goal inspect changed", b"first") + message("", b"second")[1:]
    reversed_images = [content[0], content[2], content[1]]
    added_image = content + message("", b"third")[1:]
    for altered in (changed_text, reversed_images, added_image):
        result = await boundary.state.send_message(altered, request_id="variants")
        assert not result["accepted"] and "conflict" in result["reason"].lower()
    assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
    await finish(boundary)


@pytest.mark.asyncio
async def test_pending_submission_replay_after_restart_and_discard(boundary):
    content = message("/goal inspect pending", b"pending-image")
    assert (await boundary.state.send_message(content, request_id="restart-key"))["accepted"]
    request_id = boundary.service.pending_attachment_requests("conversation-a")[0]["request_id"]
    boundary.tasks[0].cancel()
    await finish(boundary)
    path = boundary.store.db_path
    boundary.store.close()
    boundary.store = GoalStore(path)
    boundary.service = GoalService(boundary.store, daemon_id="test")
    boundary.bus.services["goal_service"] = boundary.service
    replay = await boundary.state.send_message(content, request_id="restart-key")
    assert replay["completed"] and replay["request_id"] == request_id and replay["goal_id"] is None
    assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
    assert boundary.service.discard_attachment_request("conversation-a", request_id)
    discarded = await boundary.state.send_message(content, request_id="restart-key")
    assert not discarded["accepted"] and "discarded" in discarded["reason"]


@pytest.mark.usefixtures("no_unclosed_resources")
@pytest.mark.asyncio
async def test_expired_discarded_submission_is_admitted_and_dispatched_again(boundary):
    now = [1_000_000.0]
    boundary.store._clock = lambda: now[0]
    content = message("/goal inspect expired replay", b"expired-image")

    first = await boundary.state.send_message(content, request_id="expired-key")
    assert first["accepted"]
    await finish(boundary)
    original = boundary.store.get_active("conversation-a")
    assert original is not None
    boundary.service.clear(original.goal_id)

    now[0] += 8 * 24 * 3600
    replay = await boundary.state.send_message(content, request_id="expired-key")
    assert replay["accepted"] and replay.get("completed") is not True
    assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
    await finish(boundary)

    replayed = boundary.store.get_active("conversation-a")
    assert replayed is not None and replayed.goal_id != original.goal_id
    assert boundary.service.pending_attachment_requests("conversation-a") == []


@pytest.mark.asyncio
async def test_goal_image_replay_through_socket_and_both_web_transports(boundary, monkeypatch, caplog):
    import contextlib
    import json
    import tempfile
    from pathlib import Path

    from kollabor_engine.routes import messages
    from kollabor_engine.session import EngineSession

    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_config import local_ipc
    from kollabor_rpc import RpcClient, RpcServer
    from kollabor_tui.display_tap import DisplayTap
    from plugins.hub.messenger import AgentSocketServer

    caplog.set_level("DEBUG")
    boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
    content = message("/goal inspect wire replay", b"wire-private-image")
    with tempfile.TemporaryDirectory(prefix="goal-replay-rpc-") as socket_dir:
        monkeypatch.setattr("plugins.hub.messenger.get_socket_dir", lambda: Path(socket_dir))
        rpc = RpcServer()
        register_state_handlers(rpc, boundary.state)
        tap = DisplayTap(history_size=50)
        boundary.bus.services["display_tap"] = tap
        server = AgentSocketServer(agent_id="goal-replay", on_message=None, socket_name="goal")
        server._display_tap, server._rpc_server = tap, rpc
        reader, writer = await local_ipc.connect(await server.start())
        client = RpcClient(writer)
        writer.write((json.dumps({"action": "attach", "mode": "interactive", "client_id": "engine"}) + "\n").encode())
        await writer.drain()

        async def read():
            while data := await reader.readline():
                frame = json.loads(data.decode())
                if frame.get("action") == "rpc_reply":
                    client.on_reply(frame)

        reader_task = asyncio.create_task(read())

        class Session:
            session_id = "goal-session"
            alive = True
            send_message = EngineSession.send_message
            poll_goal_reply = EngineSession.poll_goal_reply

            def __init__(self):
                self.state = RemoteStateService(client)
                self.daemon = SimpleNamespace(rpc=client)
                self.subscribers = []

            def subscribe(self):
                queue = asyncio.Queue()
                self.subscribers.append(queue)
                return queue

            def unsubscribe(self, queue):
                self.subscribers.remove(queue)

            async def refresh_history(self):
                return []

        session = Session()
        monkeypatch.setattr(messages, "get_session_registry", lambda: SimpleNamespace(get=lambda _id: session))

        async def collect(response):
            return [part async for part in response.body_iterator]

        try:
            reply_id = "goal-" + "d" * 32
            initial = await session.send_message(
                content,
                request_id="wire-stable-id",
                private_goal_reply=True,
                private_goal_reply_id=reply_id,
                goal_conversation_uid="conversation-a",
            )
            assert initial["accepted"] and initial["goal_reply_id"] == reply_id
            await asyncio.wait_for(boundary.bus.reached.wait(), 2)
            assert (await session.poll_goal_reply(reply_id))["status"] == "pending"
            saved_id = boundary.service.pending_attachment_requests("conversation-a")[0]["request_id"]
            assert initial["goal_request_id"] == saved_id
            legacy = await messages.send_message(
                session.session_id,
                messages.MessageRequest(
                    content=content,
                    request_id="wire-stable-id",
                    conversation_uid="conversation-a",
                    goal_reply_id=reply_id,
                ),
            )
            assert legacy.headers["X-Kollab-Goal-Request"] == saved_id
            assert "X-Kollab-Goal-Reply" not in legacy.headers
            pending = await asyncio.wait_for(collect(legacy), 4)
            assert saved_id in repr(pending) and len(pending) == 2
            abandoned = await messages.send_message(
                session.session_id,
                messages.MessageRequest(
                    content=content,
                    request_id="wire-stable-id",
                    conversation_uid="conversation-a",
                    goal_reply_id=reply_id,
                ),
            )
            await anext(abandoned.body_iterator)
            await abandoned.body_iterator.aclose()
            assert (await session.poll_goal_reply(reply_id))["status"] == "pending"
            command = {"type": "add-message", "message": {"id": "wire-stable-id", "parts": content}}
            pending_assistant = await messages.assistant_transport(
                session.session_id,
                messages.AssistantRequest(
                    commands=[command],
                    goal_reply_id=reply_id,
                    state={"messages": [], "conversationUid": "conversation-a"},
                ),
            )
            pending_wire = await asyncio.wait_for(collect(pending_assistant), 4)
            assert saved_id in repr(pending_wire)
            assert (await session.poll_goal_reply(reply_id))["status"] == "pending"
            assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
            boundary.bus.release.set()
            await finish(boundary)
            goal = boundary.store.get_active("conversation-a")
            original = await session.poll_goal_reply(reply_id)
            assert original["status"] == "complete" and original["success"] is True
            assistant = await messages.assistant_transport(
                session.session_id,
                messages.AssistantRequest(
                    commands=[command], state={"messages": [], "conversationUid": "conversation-a"}
                ),
            )
            receipt = await asyncio.wait_for(collect(assistant), 4)
            assert goal.goal_id in repr(receipt)
            assert boundary.store.get_active("conversation-a").goal_id == goal.goal_id
            assert not boundary.service.pending_attachment_requests("conversation-a")
            assert not session.subscribers
            boundary.identity["uid"] = "conversation-b"
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as changed:
                await messages.send_message(
                    session.session_id,
                    messages.MessageRequest(
                        content=content, request_id="wire-stable-id", conversation_uid="conversation-b"
                    ),
                )
            assert changed.value.status_code == 400 and "conflict" in str(changed.value.detail).lower()
            assert saved_id not in str(changed.value.detail)
            encoded = base64.b64encode(b"wire-private-image").decode()
            assert encoded not in caplog.text + repr(tap.get_snapshot())
        finally:
            boundary.bus.release.set()
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            reader_task.cancel()
            await asyncio.gather(reader_task, return_exceptions=True)
            await server.stop()


@pytest.mark.asyncio
async def test_cancelled_private_image_goal_cannot_stage_before_admission(boundary):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    reply_id = "goal-" + "e" * 32
    server = RpcServer()
    register_state_handlers(server, boundary.state)
    cancelled = await server.handle_wire(
        {
            "action": "rpc_request",
            "request_id": "cancel",
            "method": "state.cancel_goal_reply",
            "params": {"reply_id": reply_id},
        }
    )
    assert cancelled["result"]["cancelled"]
    accepted = await boundary.state.send_message(
        message("/goal inspect cancelled", b"cancelled-image"),
        request_id="cancelled-image-key",
        private_goal_reply=True,
        private_goal_reply_id=reply_id,
        goal_conversation_uid="conversation-a",
    )
    assert not accepted["accepted"] and "cancelled" in accepted["reason"]
    assert boundary.service.pending_attachment_requests("conversation-a") == []
    assert not boundary.tasks


@pytest.mark.asyncio
@pytest.mark.parametrize("same_reply_id", [True, False])
async def test_concurrent_private_image_replays_do_not_take_or_cancel_original(boundary, same_reply_id):
    boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
    content = message("/goal inspect concurrent", b"concurrent-image")
    reply_id = "goal-" + "a" * 32
    replay_id = reply_id if same_reply_id else "goal-" + "b" * 32

    async def submit(reply):
        return await boundary.state.send_message(
            content,
            request_id="concurrent-client-key",
            private_goal_reply=True,
            private_goal_reply_id=reply,
            goal_conversation_uid="conversation-a",
        )

    try:
        first, replay = await asyncio.gather(submit(reply_id), submit(replay_id))
        assert first["accepted"] and first["goal_reply_id"] == reply_id
        assert replay["accepted"] and replay["completed"] and replay["replayed"]
        assert "goal_reply_id" not in replay
        assert replay["goal_request_id"] == first["goal_request_id"]
        assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
        assert len(boundary.tasks) == 1
        altered = await boundary.state.send_message(
            message("/goal inspect concurrent", b"different-image"),
            request_id="concurrent-client-key",
            private_goal_reply=True,
            private_goal_reply_id=reply_id,
            goal_conversation_uid="conversation-a",
        )
        assert not altered["accepted"] and "conflict" in altered["reason"].lower()
        assert first["goal_request_id"] not in repr(altered)
        invalid = await boundary.state.send_message(
            content,
            request_id="concurrent-client-key",
            private_goal_reply=True,
            private_goal_reply_id="not-a-goal-reply",
            goal_conversation_uid="conversation-a",
        )
        assert not invalid["accepted"] and first["goal_request_id"] not in repr(invalid)
        await asyncio.wait_for(boundary.bus.reached.wait(), 2)
        assert boundary.state._goal_reply_mailbox.poll(reply_id, "conversation-a")["status"] == "pending"
    finally:
        boundary.bus.release.set()
        await finish(boundary)
    assert boundary.state._goal_reply_mailbox.poll(reply_id, "conversation-a")["success"] is True
    assert boundary.store.get_active("conversation-a") is not None


@pytest.mark.asyncio
async def test_private_image_replay_after_daemon_restart_retains_discard_fence(boundary):
    content = message("/goal inspect restart private", b"restart-private-image")
    initial = await boundary.state.send_message(
        content,
        request_id="restart-private-key",
        private_goal_reply=True,
        private_goal_reply_id="goal-" + "c" * 32,
        goal_conversation_uid="conversation-a",
    )
    assert initial["accepted"]
    request_id = initial["goal_request_id"]
    boundary.tasks[0].cancel()
    await finish(boundary)
    path = boundary.store.db_path
    boundary.store.close()
    boundary.store = GoalStore(path)
    boundary.service = GoalService(boundary.store, daemon_id="restarted")
    boundary.bus.services["goal_service"] = boundary.service
    restarted = LocalStateService(boundary.llm, boundary.llm.profile_manager, event_bus=boundary.bus)
    restarted.get_conversation_uid = lambda: boundary.identity["uid"]
    replay = await restarted.send_message(
        content,
        request_id="restart-private-key",
        private_goal_reply=True,
        private_goal_reply_id="goal-" + "f" * 32,
        goal_conversation_uid="conversation-a",
    )
    assert replay["accepted"] and replay["replayed"] and replay["completed"]
    assert replay["goal_request_id"] == request_id and "goal_reply_id" not in replay
    assert len(boundary.service.pending_attachment_requests("conversation-a")) == 1
    assert boundary.service.discard_attachment_request("conversation-a", request_id)
    discarded = await restarted.send_message(
        content,
        request_id="restart-private-key",
        private_goal_reply=True,
        private_goal_reply_id="goal-" + "f" * 32,
        goal_conversation_uid="conversation-a",
    )
    assert not discarded["accepted"] and "discarded" in discarded["reason"]


@pytest.mark.usefixtures("no_unclosed_resources")
@pytest.mark.asyncio
async def test_private_goal_result_is_not_written_to_shared_history(boundary):
    boundary.service.stage_attachment_request(
        "conversation-a", "/goal secret-private-preview", [{"ref": "secret-ref"}]
    )
    accepted = await boundary.state.send_message(
        "/goal requests", private_goal_reply=True,
        private_goal_reply_id="goal-" + "b" * 32,
        goal_conversation_uid="conversation-a",
    )
    assert accepted["accepted"]
    await finish(boundary)
    reply = boundary.state._goal_reply_mailbox.poll(accepted["goal_reply_id"], "conversation-a")
    assert "secret-private-preview" in reply["message"]
    assert "secret-private-preview" not in repr(boundary.history)
    assert reply["history_recorded"] is False

@pytest.mark.asyncio
async def test_ordered_input_dispatches_private_goal_once_and_is_owner_scoped(boundary):
    from kollabor.state.chat_stream import ChatStreamService
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.web_message_queue_runtime import register_web_message_queue_runtime
    from kollabor_rpc import RpcCallerContext, RpcServer

    server = RpcServer()
    runtime = register_web_message_queue_runtime(server, boundary.state)
    boundary.bus.services['web_message_queue_runtime'] = runtime
    stream = ChatStreamService(boundary.state)
    boundary.state.chat_stream = stream
    register_state_handlers(server, boundary.state)
    boundary.bus.services['chat_stream'] = stream
    capability = 'goal-' + 'a' * 32
    body = {'id': 'web-private-1', 'text': '/goal show', 'attachments': [],
            'goal_reply_id': capability}

    async def call(method, params, uid=501):
        return await server.handle_wire(
            {'action': 'rpc_request', 'request_id': 'test',
             'method': method, 'params': params},
            caller_context=RpcCallerContext.from_unix_peer(uid))

    try:
        first = await call('state.chat_stream.add_input', body)
        assert first['result'] == {'id': body['id'], 'state': 'queued'}
        for _ in range(100):
            if getattr(boundary.state, '_goal_reply_mailbox', None):
                break
            await asyncio.sleep(.01)
        await finish(boundary)
        mailbox = boundary.state._goal_reply_mailbox
        assert mailbox.poll(capability, 'conversation-a')['status'] == 'complete'
        owner_reply = await call('state.poll_goal_reply', {'reply_id': capability})
        assert owner_reply['result']['status'] == 'complete'
        assert 'no active goal' in owner_reply['result']['message']
        foreign_reply = await call(
            'state.poll_goal_reply', {'reply_id': capability}, uid=502
        )
        assert foreign_reply['result']['status'] == 'missing'
        assert (await call('state.chat_stream.add_input', body))['result']['id'] == body['id']
        assert (await call('state.chat_stream.add_input', {
            **body, 'goal_reply_id': 'goal-' + 'b' * 32
        }))['result']['error']
        assert (await call('state.chat_stream.add_input', body, uid=502))['result']['error']

        boundary.bus.block_on = EventType.SLASH_COMMAND_DETECTED
        second_capability = 'goal-' + 'b' * 32
        second_body = {
            'id': 'web-private-2', 'text': '/goal requests', 'attachments': [],
            'goal_reply_id': second_capability,
        }
        assert (await call('state.chat_stream.add_input', second_body))['result']['id'] == second_body['id']
        await asyncio.wait_for(boundary.bus.reached.wait(), 2)
        assert (await call(
            'state.poll_goal_reply', {'reply_id': second_capability}
        ))['result']['status'] == 'pending'
        assert (await call(
            'state.poll_goal_reply', {'reply_id': second_capability}, uid=502
        ))['result']['status'] == 'missing'
        foreign_cancel = await call(
            'state.cancel_goal_reply', {'reply_id': second_capability}, uid=502
        )
        assert foreign_cancel['result']['cancelled'] is False
        assert (await call(
            'state.poll_goal_reply', {'reply_id': second_capability}
        ))['result']['status'] == 'pending'
        cancelled = await call(
            'state.cancel_goal_reply', {'reply_id': second_capability}
        )
        assert cancelled['result']['cancelled'] is True
        boundary.bus.release.set()
        await finish(boundary)
        cancelled_reply = await call(
            'state.poll_goal_reply', {'reply_id': second_capability}
        )
        assert cancelled_reply['result']['status'] == 'complete'
        assert cancelled_reply['result']['success'] is False
        assert capability not in repr(stream.subscribe({})) + repr(boundary.events)
        assert second_capability not in repr(stream.subscribe({})) + repr(boundary.events)
        boundary.llm.submit_human_input.assert_not_awaited()
    finally:
        await runtime.close()
