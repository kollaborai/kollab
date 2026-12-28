"""Issue #3431: the inbound ACP server speaks protocol v2 to editors."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from acp._transport import memory_transport_pair
from acp.exceptions import RequestError
from acp.experimental import v2 as acp_v2
from acp.experimental.negotiation import AgentProtocolRouter

from kollabor import acp_server
from kollabor.acp_server import KollabACPAgent


class FakeEditor:
    def __init__(self):
        self.updates = []
        self.permission_requests = []
        self.permission_response = None
        self.permission_received = asyncio.Event()
        self.changed = asyncio.Event()

    async def session_update(self, session_id, update, **kwargs):
        self.updates.append((session_id, update))
        self.changed.set()

    def of(self, session_id):
        return [update for owner, update in self.updates if owner == session_id]

    async def idle(self, session_id, count=1):
        """The turn ends with an idle state, not with the prompt's response."""
        def idles():
            return [update for update in self.of(session_id)
                    if isinstance(update, acp_v2.schema.IdleSessionStateUpdate)]

        while len(idles()) < count:
            self.changed.clear()
            await asyncio.wait_for(self.changed.wait(), timeout=5)
        return idles()

    async def request_permission(self, **kwargs):
        self.permission_requests.append(kwargs)
        self.permission_received.set()
        if self.permission_response is None:
            raise AssertionError("test did not configure a permission response")
        return self.permission_response


async def _within(coro):
    return await asyncio.wait_for(coro, timeout=5)


@pytest.fixture
def engine_factory(monkeypatch):
    import kollabor_engine.session as module

    class Engine:
        instances = []

        def __init__(self, session_id, **kwargs):
            self.session_id = session_id
            self.workspace = kwargs.get("workspace")
            self.approval_mode = kwargs.get("approval_mode", "confirm_all")
            self.daemon = SimpleNamespace(rpc=SimpleNamespace(call=AsyncMock(return_value={})))
            self.state = SimpleNamespace(
                get_conversation=AsyncMock(
                    return_value=SimpleNamespace(session_id=f"native-{session_id}")
                ),
                resume_conversation=AsyncMock(return_value={}),
            )
            self.initialize = AsyncMock()
            self.shutdown = AsyncMock()
            self.refresh_history = AsyncMock(return_value=[
                {"role": "assistant", "content": "saved answer"}
            ])
            self.events = asyncio.Queue()
            self.subscribe = lambda: self.events
            self.unsubscribe = lambda events: None
            self.instances.append(self)

        @classmethod
        async def adopt(cls, found):
            return cls(found["session_id"], workspace=found["workspace"])

    monkeypatch.setattr(module, "EngineSession", Engine)
    return Engine


@pytest_asyncio.fixture
async def agent(engine_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    server_agent = KollabACPAgent()
    try:
        yield server_agent
    finally:
        await server_agent.shutdown()


def _router(agent):
    router = acp_server._create_protocol_router(agent)
    assert isinstance(router, AgentProtocolRouter)
    return router


def _editor_pair(router):
    editor_transport, agent_transport = memory_transport_pair()
    server = router.connect(agent_transport)
    editor = FakeEditor()
    client = acp_v2.ClientSideConnection(editor, editor_transport)
    return editor, client, server


def _initialize_params(version):
    return {
        "protocolVersion": version,
        "info": {"name": "fake-editor", "version": "1"},
        "capabilities": {},
    }


@pytest.mark.asyncio
async def test_server_uses_v2_router_and_refuses_v1(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        with pytest.raises(RequestError) as failure:
            await _within(client._conn.send_request("initialize", _initialize_params(1)))
        assert "Unsupported ACP protocol 1" in failure.value.data["details"]
        assert editor.updates == []
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_server_normalizes_future_version_to_v2(agent, engine_factory, tmp_path):
    _editor, client, server = _editor_pair(_router(agent))
    try:
        response = await _within(client._conn.send_request("initialize", _initialize_params(3)))
        assert response["protocolVersion"] == 2
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_new_session_prompt_and_turn_state(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        initialized = await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        assert initialized.protocol_version == 2

        created = await _within(client.new_session(cwd=str(tmp_path)))
        engine = engine_factory.instances[-1]

        async def rpc(method, params):
            if method == "state.acp_submit":
                request_id = params["request_id"]
                engine.events.put_nowait(
                    {"request_id": request_id, "type": "token", "text": "hello from Kollab"}
                )
                engine.events.put_nowait(
                    {"request_id": request_id, "type": "turn_complete", "stop_reason": "end_turn"}
                )
                return {"accepted": True}
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        response = await _within(client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="hello")],
        ))
        await editor.idle(created.session_id)

        updates = [update for session_id, update in editor.updates if session_id == created.session_id]
        assert response.message_id
        assert [update.session_update for update in updates] == [
            "user_message_chunk",
            "state_update",
            "agent_message_chunk",
            "state_update",
        ]
        assert updates[0].message_id == response.message_id
        assert updates[1].state == "running"
        assert updates[2].content.text == "hello from Kollab"
        assert updates[3].state == "idle"
        assert updates[3].stop_reason == "end_turn"
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_resume_replays_only_from_start_and_only_once(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        await _within(client.close_session(created.session_id))

        resumed = await _within(client.resume_session(
            session_id=created.session_id,
            cwd=str(tmp_path),
        ))
        assert resumed.config_options[0].current_value == "confirm_all"
        assert editor.updates == []
        await _within(client.close_session(created.session_id))

        replayed = await _within(client.resume_session(
            session_id=created.session_id,
            cwd=str(tmp_path),
            replay_from=acp_v2.schema.ReplayFromStartVariant(),
        ))
        assert replayed.config_options[0].current_value == "confirm_all"
        answers = [
            update.content.text
            for session_id, update in editor.updates
            if session_id == created.session_id
            and isinstance(update, acp_v2.schema.AgentMessageChunk)
        ]
        assert answers == ["saved answer"]
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_mode_is_a_config_option_and_set_returns_current_options(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        initialized = await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        assert initialized.capabilities.model_dump(mode="json", by_alias=True, exclude_none=True) == {
            "session": {}
        }
        created = await _within(client.new_session(cwd=str(tmp_path)))
        mode = next(option for option in created.config_options if option.category == "mode")
        assert mode.current_value == "confirm_all"
        assert [option.value for option in mode.options] == [
            "confirm_all", "default", "auto_approve_edits", "trust_all"
        ]

        changed = await _within(client.set_config_option(
            config_id=mode.config_id,
            session_id=created.session_id,
            value="trust_all",
        ))
        assert changed.config_options[0].current_value == "trust_all"
        assert engine_factory.instances[-1].approval_mode == "trust_all"
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
@pytest.mark.parametrize("choice, expected_control", [
    ("vendor-once", "vendor-once"),
    ("not-offered", "CANCEL"),
])
async def test_v2_permission_maps_structured_subject_and_refuses_unoffered_choice(
    agent, engine_factory, tmp_path, choice, expected_control
):
    editor, client, server = _editor_pair(_router(agent))
    editor.permission_response = acp_v2.schema.RequestPermissionResponse.model_validate({
        "outcome": {"outcome": "selected", "optionId": choice}
    })
    permission_answered = asyncio.Event()
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        engine = engine_factory.instances[-1]
        request_ids = []

        async def rpc(method, params):
            if method == "state.acp_submit":
                request_id = params["request_id"]
                request_ids.append(request_id)
                engine.events.put_nowait({
                    "request_id": request_id,
                    "type": "permission_request",
                    "tool_id": "vendor-tool",
                    "permission_id": "permission-1",
                    "tool_name": "Owned vendor edit",
                    "input": {"path": "owned.txt"},
                    "details": {
                        "source": "acp",
                        "acp_options": [{
                            "optionId": "vendor-once", "name": "Allow once", "kind": "allow_once"
                        }],
                    },
                })
                return {"accepted": True}
            if method == "permission.respond_owned":
                permission_answered.set()
                return {"ok": True}
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        prompt = asyncio.create_task(client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="edit")],
        ))
        await _within(editor.permission_received.wait())
        await _within(permission_answered.wait())
        engine.events.put_nowait({
            "request_id": request_ids[0], "type": "turn_complete", "stop_reason": "end_turn"
        })
        await _within(prompt)
        request = editor.permission_requests[0]
        assert request["title"] == "Owned vendor edit"
        assert request["subject"].type == "tool_call"
        assert request["subject"].tool_call.tool_call_id
        assert [option.option_id for option in request["options"]] == ["vendor-once"]
        calls = [call.args for call in engine.daemon.rpc.call.await_args_list]
        response = next(params for method, params in calls if method == "permission.respond_owned")
        if expected_control == "CANCEL":
            assert response == {"tool_id": "vendor-tool", "permission_id": "permission-1", "control": "CANCEL"}
        else:
            assert response == {
                "tool_id": "vendor-tool", "permission_id": "permission-1", "option_id": expected_control
            }
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_attach_exposes_no_mode_option_and_refuses_mode_changes(
    engine_factory, monkeypatch, tmp_path
):
    from kollabor_engine.hub_bridge import HubBridge

    monkeypatch.setattr(HubBridge, "discover_sessions", lambda self, use_cache=False: [{
        "identity": "lapis", "workspace": str(tmp_path), "session_id": "native-attached"
    }])
    attached = KollabACPAgent(attach="lapis")
    editor, client, server = _editor_pair(_router(attached))
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        assert not created.config_options
        with pytest.raises(RequestError):
            await _within(client.set_config_option(
                config_id="mode", session_id=created.session_id, value="trust_all"
            ))
        assert engine_factory.instances[-1].approval_mode == "confirm_all"
        await _within(client.close_session(created.session_id))
        assert engine_factory.instances[-1].shutdown.await_count == 1
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_cancel_finishes_idle_with_cancelled_stop_reason(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        engine = engine_factory.instances[-1]
        submit_received = asyncio.Event()

        async def rpc(method, params):
            if method == "state.acp_submit":
                engine.events.put_nowait({"request_id": params["request_id"], "type": "turn_start"})
                submit_received.set()
                return {"accepted": True}
            if method == "state.acp_cancel":
                engine.events.put_nowait({
                    "request_id": params["request_id"], "type": "turn_complete", "stop_reason": "cancelled"
                })
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        prompt = asyncio.create_task(client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="wait")],
        ))
        await _within(submit_received.wait())
        await _within(client.cancel_session(created.session_id))
        assert (await _within(prompt)).message_id
        idle = await editor.idle(created.session_id)
        assert [update.stop_reason for update in idle] == ["cancelled"]
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest_asyncio.fixture
async def turn(agent, engine_factory, tmp_path):
    """One open v2 session whose engine accepts every prompt; the test ends the turns."""
    editor, client, server = _editor_pair(_router(agent))
    await _within(client.initialize(
        protocol_version=2,
        info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
    ))
    session_id = (await _within(client.new_session(cwd=str(tmp_path)))).session_id
    engine = engine_factory.instances[-1]
    submitted = asyncio.Queue()
    state = SimpleNamespace(busy=False)  # busy: another client's turn runs, so the daemon only queues ours

    async def rpc(method, params):
        if method == "state.acp_submit":
            submitted.put_nowait(params)
            if not state.busy:
                engine.events.put_nowait({"request_id": params["request_id"], "type": "turn_start"})
            return {"accepted": True}
        if method == "state.acp_cancel":
            engine.events.put_nowait({
                "request_id": params["request_id"], "type": "turn_complete", "stop_reason": "cancelled",
                "queued": state.busy,
            })
        return {}

    engine.daemon.rpc.call.side_effect = rpc

    def send(text):
        return asyncio.create_task(client.prompt(
            session_id=session_id, prompt=[acp_v2.schema.TextContentBlock(type="text", text=text)],
        ))

    def finish(request, **event):
        engine.events.put_nowait({
            "request_id": request["request_id"], "type": "turn_complete", "stop_reason": "end_turn", **event
        })

    try:
        yield SimpleNamespace(editor=editor, client=client, engine=engine, session_id=session_id,
                              submitted=submitted, send=send, finish=finish, state=state)
    finally:
        await _within(client.close())
        await _within(server.close())


@pytest.mark.asyncio
async def test_v2_prompt_is_answered_when_accepted_not_when_the_turn_ends(turn):
    prompt = turn.send("long work")
    request = await _within(turn.submitted.get())
    response = await _within(prompt)

    updates = turn.editor.of(turn.session_id)
    assert [update.session_update for update in updates] == ["user_message_chunk", "state_update"]
    assert updates[0].message_id == response.message_id
    assert updates[1].state == "running"

    turn.finish(request)
    assert [update.stop_reason for update in await turn.editor.idle(turn.session_id)] == ["end_turn"]


@pytest.mark.asyncio
async def test_v2_refused_prompt_is_an_error_without_a_user_message_or_state(turn):
    turn.engine.daemon.rpc.call.side_effect = RuntimeError("submit failed")
    with pytest.raises(RequestError):
        await _within(turn.send("fail"))
    assert turn.editor.of(turn.session_id) == []


@pytest.mark.asyncio
async def test_v2_turn_that_fails_after_acceptance_ends_idle_with_error(turn):
    prompt = turn.send("break later")
    request = await _within(turn.submitted.get())
    assert (await _within(prompt)).message_id
    turn.finish(request, stop_reason="provider_error", error="the model is gone")

    assert [update.stop_reason for update in await turn.editor.idle(turn.session_id)] == ["error"]
    said = [update.content.text for update in turn.editor.of(turn.session_id)
            if update.session_update == "agent_message_chunk"]
    assert said == ["the model is gone"]


@pytest.mark.asyncio
async def test_v2_second_prompt_waits_until_the_running_turn_is_idle(turn):
    first = turn.send("one")
    first_request = await _within(turn.submitted.get())
    await _within(first)
    second = turn.send("two")
    await _within(turn.client.set_config_option("mode", turn.session_id, "trust_all"))  # the server saw "two" by now
    assert not second.done() and turn.submitted.empty()

    turn.finish(first_request)
    second_request = await _within(turn.submitted.get())
    second_id = (await _within(second)).message_id
    turn.finish(second_request)
    await turn.editor.idle(turn.session_id, 2)
    shape = [getattr(update, "state", update.session_update) for update in turn.editor.of(turn.session_id)]
    assert shape == ["user_message_chunk", "running", "idle"] * 2
    assert turn.editor.of(turn.session_id)[3].message_id == second_id


@pytest.mark.asyncio
async def test_v2_cancel_stops_the_turn_and_refuses_the_waiting_prompt(turn):
    first = turn.send("one")
    await _within(turn.submitted.get())
    await _within(first)
    second = turn.send("two")
    await _within(turn.client.set_config_option("mode", turn.session_id, "trust_all"))
    await _within(turn.client.cancel_session(turn.session_id))

    with pytest.raises(RequestError) as refused:
        await _within(second)
    assert refused.value.code == -32800
    assert [update.stop_reason for update in await turn.editor.idle(turn.session_id)] == ["cancelled"]

    third = turn.send("three")
    request = await _within(turn.submitted.get())
    assert request["message"] == "three"
    await _within(third)
    turn.finish(request)
    assert [update.stop_reason for update in await turn.editor.idle(turn.session_id, 2)] == ["cancelled", "end_turn"]


@pytest.mark.asyncio
@pytest.mark.parametrize("dropped_by", ["editor", "daemon"])
async def test_v2_prompt_queued_behind_another_client_is_not_answered_as_accepted(turn, dropped_by):
    turn.state.busy = True
    prompt = turn.send("queued")
    request = await _within(turn.submitted.get())
    await _within(turn.client.set_config_option("mode", turn.session_id, "trust_all"))
    assert not prompt.done() and turn.editor.of(turn.session_id) == []

    if dropped_by == "editor":
        await _within(turn.client.cancel_session(turn.session_id))
    else:
        turn.finish(request, stop_reason="cancelled", queued=True)
    with pytest.raises(RequestError) as refused:
        await _within(prompt)
    assert refused.value.code == -32800
    assert turn.editor.of(turn.session_id) == []


@pytest.mark.asyncio
async def test_v2_close_ends_the_running_turn_as_cancelled(agent, turn):
    prompt = turn.send("one")
    await _within(turn.submitted.get())
    await _within(prompt)
    await _within(turn.client.close_session(turn.session_id))
    assert [update.stop_reason for update in await turn.editor.idle(turn.session_id)] == ["cancelled"]
    assert turn.session_id not in agent.sessions


@pytest.mark.asyncio
async def test_v2_tool_start_and_followup_use_distinct_update_types(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        engine = engine_factory.instances[-1]

        async def rpc(method, params):
            if method == "state.acp_submit":
                request_id = params["request_id"]
                for event in [
                    {"type": "tool_start", "tool_id": "tool-1", "tool_name": "file_write",
                     "input": {"path": "owned.txt"}},
                    {"type": "tool_result", "tool_id": "tool-1", "success": True,
                     "output": "saved", "metadata": {"diffs": [{
                         "path": "owned.txt", "old_text": "before\n", "new_text": "after\n"
                     }]}},
                    {"type": "turn_complete", "stop_reason": "end_turn"},
                ]:
                    engine.events.put_nowait({"request_id": request_id, **event})
                return {"accepted": True}
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        await _within(client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="write")],
        ))
        await editor.idle(created.session_id)
        tool_updates = [
            update for session_id, update in editor.updates
            if session_id == created.session_id
            and isinstance(update, (acp_v2.schema.SessionToolCallUpdate,
                                    acp_v2.schema.ToolCallContentChunkUpdate))
        ]
        assert [update.session_update for update in tool_updates] == [
            "tool_call_update", "tool_call_update", "tool_call_content_chunk", "tool_call_content_chunk"
        ]
        assert tool_updates[0].status == "in_progress"
        assert tool_updates[1].status == "completed"
        assert tool_updates[2].content.content.text == "saved"
        assert tool_updates[3].content.changes[0].path == "owned.txt"
        assert "+after" in tool_updates[3].content.patch.text
    finally:
        await _within(client.close())
        await _within(server.close())


def test_v2_diff_patch_marks_missing_final_newline():
    diff = acp_server._ACPServerV2Connection._tool_content({
        "type": "diff",
        "path": "owned.txt",
        "oldText": "before",
        "newText": "after",
    })

    assert diff.patch is not None
    assert "-before\n\\ No newline at end of file\n+after\n\\ No newline at end of file\n" in diff.patch.text


@pytest.mark.asyncio
async def test_v2_turn_forwards_usage_title_and_plan_and_survives_an_unknown_update(agent, engine_factory, tmp_path):
    editor, client, server = _editor_pair(_router(agent))
    try:
        await _within(client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        ))
        created = await _within(client.new_session(cwd=str(tmp_path)))
        engine = engine_factory.instances[-1]

        async def rpc(method, params):
            if method == "state.acp_submit":
                request_id = params["request_id"]
                for event in (
                    {"type": "usage_update",
                     "payload": {"sessionUpdate": "usage_update", "used": 12, "size": 200}},
                    {"type": "acp_update",
                     "update": {"sessionUpdate": "session_info_update", "title": "Greeting"}},
                    # v2 has no mode update (a mode is a config option); it must not end the turn.
                    {"type": "acp_update",
                     "update": {"sessionUpdate": "current_mode_update", "currentModeId": "code"}},
                    {"type": "acp_update",
                     "update": {"sessionUpdate": "plan", "entries": [
                         {"content": "step", "priority": "medium", "status": "pending"}]}},
                    {"type": "token", "text": "done"},
                    {"type": "turn_complete", "stop_reason": "end_turn"},
                ):
                    engine.events.put_nowait({"request_id": request_id, **event})
                return {"accepted": True}
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        await _within(client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="hello")],
        ))
        await editor.idle(created.session_id)

        updates = [update for session_id, update in editor.updates if session_id == created.session_id]
        kinds = [update.session_update for update in updates]
        assert kinds == [
            "user_message_chunk", "state_update", "usage_update", "session_info_update", "plan_update",
            "agent_message_chunk", "state_update",
        ]
        assert (updates[2].used, updates[2].size) == (12, 200)
        assert updates[3].title == "Greeting"
        assert [entry.content for entry in updates[4].plan.entries] == ["step"]
        assert updates[-1].state == "idle" and updates[-1].stop_reason == "end_turn"
    finally:
        await client.close()
        await server.close()
