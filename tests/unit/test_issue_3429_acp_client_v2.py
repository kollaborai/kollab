"""Issue #3429: the ACP client negotiates protocol v2 and falls back to v1.

The fake adapter speaks JSON-RPC over the SDK's message transport, so the real
SDK connections validate every frame. No adapter process is started.
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import acp
import pytest
from acp.experimental import v2 as acp_v2

from kollabor.llm import acp_bridge as bridge_mod
from kollabor.llm.acp_bridge import ACPError, ACPPermissionBridge, ACPProfile, ACPRunner

MODE_OPTION = {
    "type": "select", "configId": "approval", "name": "Mode", "category": "mode",
    "currentValue": "agent",
    "options": [{"value": "agent", "name": "Agent"}, {"value": "read-only", "name": "Read only"}],
}
pytestmark = pytest.mark.asyncio

BOOL_OPTION = {"type": "boolean", "configId": "fast", "name": "Fast", "currentValue": False}


class FakeTransport:
    """One adapter process as seen from the wire."""

    def __init__(self, adapter):
        self.adapter = adapter
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.replies: dict[int, asyncio.Future] = {}
        self._next_id = 100

    async def send(self, message):
        if "method" not in message:
            self.replies.pop(message["id"]).set_result(message)
            return
        self.adapter.received.append(message)
        self.adapter.spawn(self.adapter.handle(self, message))

    async def receive(self):
        return await self.inbox.get()

    async def close(self):
        self.inbox.put_nowait(None)

    def respond(self, message, result=None, error=None):
        body = {"error": error} if error else {"result": {} if result is None else result}
        self.inbox.put_nowait({"jsonrpc": "2.0", "id": message["id"], **body})

    def update(self, **update):
        self.inbox.put_nowait({"jsonrpc": "2.0", "method": "session/update",
                               "params": {"sessionId": "s1", "update": update}})

    def state(self, state, **extra):
        self.update(sessionUpdate="state_update", state=state, **extra)

    def say(self, text, message_id="m1"):
        self.update(sessionUpdate="agent_message_chunk", messageId=message_id,
                    content={"type": "text", "text": text})

    async def ask(self, params):
        self._next_id += 1
        future = asyncio.get_running_loop().create_future()
        self.replies[self._next_id] = future
        self.inbox.put_nowait({"jsonrpc": "2.0", "id": self._next_id,
                               "method": "session/request_permission", "params": params})
        return await future


class FakeAdapter:
    def __init__(self, version=2, meta=None):
        self.version = version
        self.meta = meta
        self.received: list[dict] = []
        self.events: list[str] = []
        self.transports: list[FakeTransport] = []
        self.tasks: set[asyncio.Task] = set()
        self.on_initialize = None
        self.on_prompt = None
        self.prompted = asyncio.Event()

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)

    def calls(self, method):
        return [m.get("params") for m in self.received if m["method"] == method]

    def connect(self):
        transport = FakeTransport(self)
        self.transports.append(transport)
        return transport

    async def handle(self, wire, message):
        method, params = message["method"], message.get("params") or {}
        if "id" not in message:
            if method == "session/cancel" and self.version == 2:
                wire.state("idle", stopReason="cancelled")
            return
        if method == "initialize":
            if self.on_initialize is not None:
                self.on_initialize(wire, message)
            elif self.version == 2 and params["protocolVersion"] == 2:
                wire.respond(message, {
                    "protocolVersion": 2, "info": {"name": "fake", "version": "1"},
                    "capabilities": {"session": {"prompt": {"image": {}}}},
                    **({"_meta": self.meta} if self.meta else {}),
                })
            else:
                wire.respond(message, {
                    "protocolVersion": 1, "agentCapabilities": {},
                    **({"_meta": self.meta} if self.meta else {}),
                })
        elif method == "session/new":
            options = [MODE_OPTION, BOOL_OPTION] if self.version == 2 else []
            wire.respond(message, {"sessionId": "s1", "configOptions": options})
        elif method == "session/resume":
            wire.respond(message, {"configOptions": [MODE_OPTION]})
        elif method == "session/set_config_option":
            key = "value"
            changed = dict(MODE_OPTION if params["configId"] == "approval" else BOOL_OPTION)
            changed["currentValue"] = params[key]
            wire.respond(message, {"configOptions": [changed]})
        elif method == "session/prompt":
            self.prompted.set()
            if self.on_prompt is not None:
                await self.on_prompt(wire, message)
            elif self.version == 2:
                wire.respond(message, {"messageId": "u1"})
                wire.state("running")
                wire.say("hello")
                wire.state("idle", stopReason="end_turn")
            else:
                wire.update(sessionUpdate="agent_message_chunk",
                            content={"type": "text", "text": "hello v1"})
                wire.respond(message, {"stopReason": "end_turn"})
        else:
            wire.respond(message, {})


class FakeProcess:
    pid = 999_999_999
    returncode = None
    stdin = stdout = stderr = None

    def __init__(self):
        self.exited = asyncio.Event()

    async def wait(self):
        await self.exited.wait()
        return 0


@pytest.fixture
def adapters(monkeypatch, tmp_path):
    """Route process launch and SDK connections to the adapter under test."""
    monkeypatch.setenv("HOME", str(tmp_path))
    box = SimpleNamespace(current=None)

    async def launch(*args, **kwargs):
        box.current.events.append("launch")
        return FakeProcess()

    async def reap(runner):
        connection, runner._connection, runner._process = runner._connection, None, None
        if connection is not None:
            box.current.events.append("reap")
            await connection.close()

    async def nothing(runner):
        return None

    real_v1, real_v2 = acp.connect_to_agent, acp_v2.connect_to_agent
    monkeypatch.setattr(bridge_mod.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(acp, "connect_to_agent",
                        lambda client, *_a, **kw: real_v1(client, box.current.connect(), **kw))
    monkeypatch.setattr(acp_v2, "connect_to_agent",
                        lambda client, *_a, **kw: real_v2(client, box.current.connect(), **kw))
    monkeypatch.setattr(ACPRunner, "_terminate_process_locked", reap)
    monkeypatch.setattr(ACPRunner, "_track_process_tree", nothing)
    monkeypatch.setattr(ACPRunner, "_drain_stderr", nothing)
    monkeypatch.setattr(ACPRunner, "_refresh_process_tree", lambda self: None)
    monkeypatch.setattr(ACPRunner, "_recover_session_processes", lambda self: None)
    monkeypatch.setattr(ACPRunner, "_live_owned_processes", lambda self: [])
    monkeypatch.setattr(ACPRunner, "_owned_process_group_exists", lambda self: False)

    runners: list[ACPRunner] = []

    def make(adapter, **kwargs):
        box.current = adapter
        runner = ACPRunner(
            ACPProfile("fake", (sys.executable,), cwd=str(tmp_path)),
            remember_options=False, persist_profile_resolution=False, **kwargs,
        )
        runners.append(runner)
        return runner

    yield make


async def _turn(runner, text="hi"):
    return await asyncio.wait_for(runner.prompt(text), timeout=5)


async def test_v2_handshake(adapters):
    adapter = FakeAdapter()
    runner = adapters(adapter)
    assert runner.protocol_status == "ACP protocol: unknown"
    await runner.start()
    try:
        assert runner.protocol_status == "ACP protocol: v2"
        assert adapter.events == ["launch"]
        sent = adapter.calls("initialize")[0]
        assert sent["protocolVersion"] == 2
        assert sent["info"]["name"] == "kollab"
        assert runner.supports_image_input
        result = await _turn(runner)
        assert (result.text, result.stop_reason) == ("hello", "end_turn")
    finally:
        await runner.close()


async def test_v1_answer_restarts_a_fresh_process_on_v1(adapters):
    adapter = FakeAdapter(version=1)
    runner = adapters(adapter)
    await runner.start()
    try:
        assert adapter.events[:3] == ["launch", "reap", "launch"]
        assert [p["protocolVersion"] for p in adapter.calls("initialize")] == [2, 1]
        assert len(adapter.calls("session/new")) == 1
        assert runner.protocol_status == "ACP protocol: v1 (transition)"
        assert (await _turn(runner)).text == "hello v1"
    finally:
        await runner.close()


def _silent(wire, message):
    return None


def _auth_failure(wire, message):
    wire.respond(message, error={"code": -32000, "message": "Authentication required"})


def _malformed(wire, message):
    wire.respond(message, {"protocolVersion": 2, "capabilities": {}})


def _no_version(wire, message):
    wire.respond(message, {"agentCapabilities": {}})


@pytest.mark.parametrize("behaviour", [_silent, _auth_failure, _malformed, _no_version])
async def test_no_downgrade_without_an_explicit_mismatch(adapters, behaviour):
    adapter = FakeAdapter()
    adapter.on_initialize = behaviour
    runner = adapters(adapter, startup_timeout=0.2)
    try:
        with pytest.raises((ACPError, asyncio.TimeoutError)):
            await runner.start()
        assert adapter.events.count("launch") == 1
        assert len(adapter.calls("initialize")) == 1
        assert not adapter.calls("session/new")
        assert runner.protocol_status == "ACP protocol: unknown"
    finally:
        await runner.close()


async def test_updates_before_the_response_and_only_the_matching_idle_finishes(adapters):
    adapter = FakeAdapter()
    release = asyncio.Event()

    async def prompt(wire, message):
        wire.state("idle", stopReason="refusal")  # stale: nothing of this turn yet
        wire.state("running")
        wire.say("early ")
        wire.respond(message, {"messageId": "u1"})
        wire.say("late")
        await release.wait()
        wire.state("idle", stopReason="end_turn")

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    await runner.start()
    try:
        turn = asyncio.create_task(runner.prompt("hi"))
        await adapter.prompted.wait()
        await asyncio.wait({turn}, timeout=0.1)
        assert not turn.done()
        release.set()
        result = await asyncio.wait_for(turn, timeout=5)
        assert (result.text, result.stop_reason) == ("early late", "end_turn")
    finally:
        await runner.close()


async def test_full_message_update_does_not_duplicate_streamed_text(adapters):
    adapter = FakeAdapter()

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})
        wire.state("running")
        wire.say("par")
        wire.update(sessionUpdate="agent_message", messageId="m1",
                    content=[{"type": "text", "text": "partial"}])
        wire.state("idle")

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    await runner.start()
    try:
        result = await _turn(runner)
        assert result.text == "partial"
        assert result.stop_reason is None
        assert result.end_frame["outcome"] == "failed"
    finally:
        await runner.close()


async def test_missing_state_is_a_protocol_error(adapters):
    adapter = FakeAdapter()

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    runner.state_timeout = 0.05
    await runner.start()
    try:
        with pytest.raises(ACPError, match="ACP adapter protocol error"):
            await _turn(runner)
        assert len(adapter.calls("session/prompt")) == 1
    finally:
        await runner.close()


async def test_cancel_finishes_on_the_cancelled_idle(adapters):
    adapter = FakeAdapter()

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})
        wire.state("running")

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    await runner.start()
    try:
        turn = asyncio.create_task(runner.prompt("hi"))
        await adapter.prompted.wait()
        await asyncio.wait_for(runner.cancel(), timeout=5)
        with pytest.raises(ACPError, match="cancelled"):
            await turn
        assert adapter.calls("session/cancel")
        assert adapter.events.count("launch") == 1
    finally:
        await runner.close()


async def test_queued_prompt_waits_for_idle(adapters):
    adapter = FakeAdapter()
    release = asyncio.Event()

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})
        wire.state("running")
        await release.wait()
        wire.state("idle", stopReason="end_turn")

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    await runner.start()
    try:
        first = asyncio.create_task(runner.prompt("one"))
        await adapter.prompted.wait()
        second = runner.admit("two", request_id="two", source="rpc")
        await asyncio.wait({first, second.future}, timeout=0.1)
        assert len(adapter.calls("session/prompt")) == 1
        release.set()
        await asyncio.wait_for(asyncio.gather(first, second.future), timeout=5)
        assert len(adapter.calls("session/prompt")) == 2
    finally:
        await runner.close()


async def test_mode_and_config_options(adapters):
    adapter = FakeAdapter()
    runner = adapters(adapter)
    await runner.start()
    try:
        assert [o["id"] for o in runner.config_options] == ["approval", "fast"]
        assert runner.session_mode == "agent"
        assert [m["id"] for m in runner.session_modes["availableModes"]] == ["agent", "read-only"]
        await runner._connection.set_session_mode(session_id="s1", mode_id="read-only")
        sent = adapter.calls("session/set_config_option")[-1]
        assert (sent["configId"], sent["value"], sent["type"]) == ("approval", "read-only", "id")
        assert runner.config_options[0]["currentValue"] == "read-only"
        assert not adapter.calls("session/set_mode")
    finally:
        await runner.close()


async def test_boolean_config_option(adapters):
    adapter = FakeAdapter()
    runner = adapters(adapter)
    await runner.start()
    try:
        options = await runner.set_config_option("fast", True)
        sent = adapter.calls("session/set_config_option")[-1]
        assert (sent["value"], sent["type"]) == (True, "boolean")
        assert options[0]["currentValue"] is True
    finally:
        await runner.close()


COMMAND_SUBJECT = {"type": "command", "command": "make test", "cwd": "/tmp", "toolCallId": "t1"}
ALLOW = {"optionId": "yes", "name": "Allow", "kind": "allow_once"}


@pytest.mark.parametrize("subject, options, answer, asked, outcome", [
    (COMMAND_SUBJECT, [ALLOW], "yes", True, {"outcome": "selected", "optionId": "yes"}),
    ({"type": "tool_call", "toolCall": {"toolCallId": "t1", "kind": "execute",
                                        "rawInput": {"command": "make test"}}},
     [ALLOW], "yes", True, {"outcome": "selected", "optionId": "yes"}),
    (None, [ALLOW], "yes", False, {"outcome": "cancelled"}),
    ({"type": "_future"}, [ALLOW], "yes", False, {"outcome": "cancelled"}),
    (COMMAND_SUBJECT, [{**ALLOW, "kind": "_future"}], "yes", False, {"outcome": "cancelled"}),
    (COMMAND_SUBJECT, [ALLOW], "not-offered", True, {"outcome": "cancelled"}),
])
async def test_permission_subject_fails_closed(adapters, subject, options, answer, asked, outcome):
    adapter = FakeAdapter()
    requests, replies = [], []

    async def decide(request):
        requests.append(request)
        return answer

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})
        wire.state("running")
        params = {"sessionId": "s1", "title": "Run", "options": options}
        if subject is not None:
            params["subject"] = subject
        replies.append(await wire.ask(params))
        wire.state("idle", stopReason="end_turn")

    adapter.on_prompt = prompt
    runner = adapters(adapter, permission_bridge=ACPPermissionBridge(decide))
    await runner.start()
    try:
        turn = asyncio.create_task(runner.prompt("hi"))
        await asyncio.wait({turn}, timeout=5)
        assert replies[0]["result"]["outcome"] == outcome
        assert bool(requests) is asked
        if asked:
            assert requests[0].operation == {"kind": "execute", "command": "make test"}
    finally:
        await runner.close()


async def test_resume_without_replay_and_load_with_replay(adapters):
    adapter = FakeAdapter()
    first = adapters(adapter)
    await first.start()
    binding = first.binding
    await first.close()

    second = adapters(adapter)
    await second.start(binding)
    try:
        assert second.resume_mode == "resumed"
        assert "replayFrom" not in adapter.calls("session/resume")[0]
        assert len(adapter.calls("session/new")) == 1
        await second._connection.load_session(session_id="s1", cwd=second.workspace, mcp_servers=[])
        assert adapter.calls("session/resume")[1]["replayFrom"] == {"type": "start"}
        assert not adapter.calls("session/load")
    finally:
        await second.close()


async def test_discovery_probe_keeps_its_own_version(adapters):
    active = adapters(FakeAdapter())
    await active.start()
    probe = adapters(FakeAdapter(version=1))
    await probe.start()
    try:
        assert probe.protocol_status == "ACP protocol: v1 (transition)"
        assert active.protocol_status == "ACP protocol: v2"
    finally:
        await probe.close()
        await active.close()


@pytest.mark.parametrize("meta, supported", [(None, False), ({"steering": {"supported": True}}, True)])
async def test_steering_needs_the_v2_advertisement(adapters, meta, supported):
    adapter = FakeAdapter(meta=meta)

    async def prompt(wire, message):
        wire.respond(message, {"messageId": "u1"})
        wire.state("running")

    adapter.on_prompt = prompt
    runner = adapters(adapter)
    await runner.start()
    try:
        turn = asyncio.create_task(runner.prompt("hi"))
        await adapter.prompted.wait()
        assert await runner.steer("more", origin={"operator": True}) is supported
        assert len(adapter.calls("_session/steering")) == int(supported)
        turn.cancel()
    finally:
        await runner.close()


@pytest.mark.parametrize("meta, supported", [(None, False), ({"steering": {"supported": True}}, True)])
async def test_a_v1_connection_steers_on_its_own_advertisement(adapters, meta, supported):
    # Steering is Kollab's own extension and real v1 adapters accept it today.
    runner = adapters(FakeAdapter(version=1, meta=meta))
    await runner.start()
    try:
        assert runner.protocol_status == "ACP protocol: v1 (transition)"
        assert runner.supports_steering is supported
    finally:
        await runner.close()


async def test_a_failed_restart_drops_the_previous_answers_steering(adapters):
    adapter = FakeAdapter(meta={"steering": {"supported": True}})
    runner = adapters(adapter)
    await runner.start()
    assert runner.supports_steering is True
    await runner.close()
    adapter.on_initialize = lambda wire, message: wire.respond(message, {"protocolVersion": 3})
    with pytest.raises(ACPError):
        await runner.start()
    assert runner.supports_steering is False


async def test_model_panel_shows_the_negotiated_version():
    from kollabor.panels.model import ModelPanel

    service = SimpleNamespace(protocol_status="ACP protocol: v2",
                              advertised_config_options=lambda: [])
    ctx = SimpleNamespace(
        _profile_manager=SimpleNamespace(
            get_active_profile=lambda: SimpleNamespace(get_provider=lambda: "acp", name="fake")),
        _event_bus=SimpleNamespace(get_service=lambda name: service),
    )
    panel = await ModelPanel().describe(ctx, {})
    assert "ACP protocol: v2" in panel["scope_note"]
