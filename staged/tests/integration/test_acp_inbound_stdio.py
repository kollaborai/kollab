"""Actual CLI stdio and daemons, using an owned local API and SDK harness fixture."""

import asyncio
import contextlib
import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from acp.experimental import v2 as acp_v2
from acp.schema import SessionNotification
from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
NO_FINAL_NEWLINE_DIFF = (
    "-before\n"
    "\\ No newline at end of file\n"
    "+after\n"
    "\\ No newline at end of file\n"
)

SDK_AGENT = r"""
import asyncio, os, uuid
from pathlib import Path
import acp
from acp.exceptions import RequestError
from acp.schema import (
    AgentCapabilities, AgentMessageChunk, CloseSessionResponse,
    InitializeResponse, LoadSessionResponse, NewSessionResponse,
    PermissionOption, PromptResponse, ResumeSessionResponse,
    TextContentBlock, ToolCallProgress, ToolCallStart, ToolCallUpdate,
)
Path("owned-adapter-pid.txt").write_text(str(os.getpid()))
with Path("owned-adapter-pids.txt").open("a") as stream:
    stream.write(str(os.getpid()) + "\n")

class Agent:
    def __init__(self):
        self.cancelled = asyncio.Event()

    def on_connect(self, connection):
        self.connection = connection

    async def initialize(self, protocol_version, **kwargs):
        if os.environ.get("OWNED_ACP_SCENARIO") == "startup-auth":
            raise RequestError.auth_required({"reason": "OWNED login required"})
        return InitializeResponse(protocolVersion=1, agentCapabilities=AgentCapabilities(
            loadSession=True, sessionCapabilities={"resume": {}, "close": {}}))

    def record(self, method):
        with Path("owned-session-methods.txt").open("a") as stream:
            stream.write(method + "\n")

    async def new_session(self, cwd, mcp_servers=None, **kwargs):
        self.record("new")
        return NewSessionResponse(sessionId="owned-sdk-session")

    async def resume_session(self, cwd, session_id, mcp_servers=None, **kwargs):
        self.record("resume")
        return ResumeSessionResponse()

    async def load_session(self, cwd, session_id, mcp_servers=None, **kwargs):
        self.record("load")
        return LoadSessionResponse()

    async def close_session(self, session_id, **kwargs):
        self.record("close")
        return CloseSessionResponse()

    async def prompt(self, session_id, prompt, **kwargs):
        if os.environ.get("OWNED_ACP_SCENARIO") == "prompt-auth":
            raise RequestError.auth_required({"reason": "OWNED login expired"})
        # Reuse is an explicit incompatible-provider regression, not the normal fixture.
        tool_id = "owned-vendor-edit" if os.environ.get("OWNED_ACP_SCENARIO") == "reuse-tool-id" else uuid.uuid4().hex
        diff_path = str(Path("vendor.txt").resolve())
        await self.connection.session_update(session_id, ToolCallStart(
            sessionUpdate="tool_call", toolCallId=tool_id,
            title="Owned vendor edit", kind="edit", status="pending",
            rawInput={"path": "vendor.txt", "content": "after"}))
        result = await self.connection.request_permission(session_id=session_id,
            tool_call=ToolCallUpdate(toolCallId=tool_id, title="Owned vendor edit", kind="edit"),
            options=[PermissionOption(optionId="vendor-once", name="Allow once", kind="allow_once"),
                     PermissionOption(optionId="vendor-deny", name="Deny once", kind="reject_once"),
                     PermissionOption(optionId="vendor-always", name="Always", kind="allow_always")])
        selected = getattr(result.outcome, "optionId", None)
        if selected is None:
            return PromptResponse(stopReason="cancelled")
        permitted = selected in {"vendor-once", "vendor-always"}
        if permitted and os.environ.get("OWNED_ACP_SCENARIO") == "wait-cancel":
            await self.connection.session_update(session_id, ToolCallProgress(
                sessionUpdate="tool_call_update", toolCallId=tool_id,
                title="Owned vendor waiting", status="in_progress", rawOutput=0,
                content=[{"type": "content", "content": {"type": "text", "text": "waiting"}},
                         {"type": "diff", "path": diff_path, "oldText": "before", "newText": "after"}]))
            await self.connection.session_update(session_id, AgentMessageChunk(
                sessionUpdate="agent_message_chunk", content=TextContentBlock(type="text", text="OWNED SDK PARTIAL")))
            await self.cancelled.wait()
            return PromptResponse(stopReason="cancelled")
        if permitted:
            Path("vendor.txt").write_text("after")
        await self.connection.session_update(session_id, ToolCallProgress(
            sessionUpdate="tool_call_update", toolCallId=tool_id,
            title="Owned vendor edited", status="completed" if permitted else "failed",
            content=[{"type": "content", "content": {"type": "text", "text": "edited" if permitted else "denied"}},
                     {"type": "diff", "path": diff_path, "oldText": "before", "newText": "after"}],
            rawOutput={"message": "edited" if permitted else "denied"}))
        await self.connection.session_update(session_id, AgentMessageChunk(
            sessionUpdate="agent_message_chunk", content=TextContentBlock(type="text",
                text="OWNED SDK ANSWER" if permitted else "OWNED SDK DENIED")))
        return PromptResponse(stopReason="end_turn")

    async def cancel(self, session_id, **kwargs):
        Path("owned-observed-sdk-cancel.txt").write_text("cancelled")
        self.cancelled.set()
        return None

asyncio.run(acp.run_agent(Agent(), use_unstable_protocol=True))
"""

PRINT_BOOTSTRAP = """
import os
from kollabor.acp_server import KollabACPAgent
from kollabor_cli_main import cli_main
original = KollabACPAgent.initialize
async def noisy_initialize(self, *args, **kwargs):
    print("OWNED stray Python print", flush=True)
    os.write(1, b"OWNED stray descriptor write\\n")
    return await original(self, *args, **kwargs)
KollabACPAgent.initialize = noisy_initialize
cli_main()
"""


class ProtocolFailure(Exception):
    def __init__(self, error):
        self.error = error
        super().__init__(str(error))


def tool_card_body(card):
    """Compare saved provider payloads without the inbound emission ID."""
    return {key: value for key, value in card.items() if key != "toolCallId"}


def assert_turn(connection, session_id, response, stop_reason):
    message_id = response["messageId"]
    echoed = [
        row["update"]["messageId"]
        for row in connection.updates
        if row["sessionId"] == session_id and row["update"].get("sessionUpdate") == "user_message_chunk"
    ]
    assert echoed[-1] == message_id
    assert connection.stop_reason(session_id) == stop_reason


def v2_tool_updates(rows):
    updates = []
    for row in rows:
        update = row.get("update", row)
        if update.get("sessionUpdate") in {"tool_call_update", "tool_call_content_chunk"}:
            updates.append(update)
    return updates


def v2_tool_starts(rows):
    return [
        update for update in v2_tool_updates(rows)
        if update["sessionUpdate"] == "tool_call_update" and update.get("status") in {"pending", "in_progress"}
    ]


def v2_tool_results(rows):
    return [
        update for update in v2_tool_updates(rows)
        if update["sessionUpdate"] == "tool_call_update"
        and update.get("status") in {"completed", "failed", "cancelled"}
    ]


def v2_tool_content(rows):
    return [update for update in v2_tool_updates(rows) if update["sessionUpdate"] == "tool_call_content_chunk"]


class StdioClient:
    def __init__(self, process, permission_choice=None):
        self.process = process
        self.pending = {}
        self.trace = []
        self.sent = []
        self.updates = []
        self.idle_updates = {}
        self.permissions = []
        self.bad_lines = []
        self.sequence = 0
        self.permission_choice = permission_choice
        self.reader = asyncio.create_task(self._read())
        self.stderr = asyncio.create_task(process.stderr.read())

    async def _write(self, data):
        self.sent.append(data)
        self.process.stdin.write((json.dumps(data) + "\n").encode())
        await self.process.stdin.drain()

    async def _read(self):
        while line := await self.process.stdout.readline():
            try:
                message = json.loads(line)
            except ValueError, UnicodeDecodeError:
                self.bad_lines.append(line)
                continue
            self.trace.append(message)
            if message.get("method") == "session/request_permission":
                self.permissions.append(message["params"])
                choice = self.permission_choice or next(
                    option["optionId"] for option in message["params"]["options"] if option["kind"] == "allow_once"
                )
                await self._write(
                    {
                        "jsonrpc": "2.0",
                        "id": message["id"],
                        "result": {"outcome": {"outcome": "selected", "optionId": choice}},
                    }
                )
            elif message.get("method") == "session/update":
                parsed = acp_v2.schema.UpdateSessionNotification.model_validate(message["params"])
                update = parsed.model_dump(mode="json", by_alias=True, exclude_none=True)
                self.updates.append(update)
                if update["update"].get("sessionUpdate") == "state_update" and update["update"].get("state") == "idle":
                    self.idle_updates.setdefault(parsed.session_id, []).append(update["update"])
            elif message.get("id") in self.pending:
                future = self.pending.pop(message["id"])
                if future.done():
                    continue
                if "error" in message:
                    future.set_exception(ProtocolFailure(message["error"]))
                else:
                    future.set_result(message.get("result"))

    async def rpc(self, method, params, timeout=45):
        self.sequence += 1
        future = asyncio.get_running_loop().create_future()
        self.pending[self.sequence] = future
        await self._write({"jsonrpc": "2.0", "id": self.sequence, "method": method, "params": params})
        try:
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            shapes = [
                (item.get("id"), item.get("method"), (item.get("params") or {}).get("update", {}).get("sessionUpdate"))
                for item in self.trace
            ]
            raise AssertionError(f"{method} timed out; protocol trace shapes: {shapes}") from exc

    async def turn(self, params, timeout=45):
        """Send a prompt and wait for the idle state that ends its turn; return the prompt's own response."""
        session_id = params["sessionId"]
        seen = len(self.idle_updates.get(session_id, []))
        response = await self.rpc("session/prompt", params, timeout)

        async def idle():
            while len(self.idle_updates.get(session_id, [])) <= seen:
                await asyncio.sleep(0.01)

        await asyncio.wait_for(idle(), timeout)
        return response

    async def initialize(self):
        return await self.rpc("initialize", {
            "protocolVersion": 2,
            "info": {"name": "owned-kollab-editor", "version": "1"},
            "capabilities": {},
        })

    async def resume(self, session_id, cwd, *, replay_from_start=False):
        params = {"sessionId": session_id, "cwd": str(cwd), "mcpServers": []}
        if replay_from_start:
            params["replayFrom"] = {"type": "start"}
        return await self.rpc("session/resume", params)

    async def set_config_option(self, session_id, value, config_id="mode"):
        return await self.rpc("session/set_config_option", {
            "sessionId": session_id,
            "configId": config_id,
            "type": "id",
            "value": value,
        })

    def stop_reason(self, session_id):
        updates = self.idle_updates.get(session_id, [])
        return updates[-1].get("stopReason") if updates else None

    async def close(self):
        if self.process.stdin and not self.process.stdin.is_closing():
            self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 15)
        except asyncio.TimeoutError:
            self.process.terminate()
            await asyncio.wait_for(self.process.wait(), 5)
        await self.reader
        await self.stderr


@contextlib.asynccontextmanager
async def client(workspace, home, profile=None, attach=None, permission_choice=None, startup_noise=False):
    # Deliberately exclude the caller's credentials, config roots and profile overrides.
    env = {
        "HOME": str(home),
        # A source checkout runs in the dev channel, whose config root is not HOME/.kollab;
        # name the root the fixtures write to.
        "KOLLAB_CONFIG_DIR": str(config_root(home)),
        "KOLLAB_HUB_SOCKET_ROOT": str(hub_root(home)),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(ROOT),
        "KOLLAB_NO_KEYRING": "1",
        "TERM": "dumb",
    }
    argv = [sys.executable, "-u", str(ROOT / "kollabor_cli_main.py"), "acp"]
    if startup_noise:
        argv = [sys.executable, "-u", "-c", PRINT_BOOTSTRAP, "acp"]
    if profile:
        argv += ["--llm", profile]
    if attach:
        argv += ["--attach", attach]
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=workspace,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=50 * 1024 * 1024,
    )
    connection = StdioClient(process, permission_choice)
    try:
        yield connection
    finally:
        try:
            await connection.close()
        finally:
            evidence = {
                "sent": connection.sent,
                "received": connection.trace,
                "stdout_non_protocol_lines": len(connection.bad_lines),
                "exit_code": process.returncode,
            }
            (workspace.parent / f"stdio-{process.pid}.json").write_text(json.dumps(evidence, indent=2))


@contextlib.asynccontextmanager
async def local_provider(
    final_release=None,
    tool_command="printf 'owned output' > owned.txt",
    tool_name="terminal",
    tool_input=None,
    xml_terminal=False,
):
    calls = []

    async def models(request):
        return web.json_response({"object": "list", "data": [{"id": "owned-native", "object": "model"}]})

    async def completion(request):
        body = await request.json()
        calls.append(body)
        if xml_terminal:
            # Repeat the actual XML parser's terminal_0 on each human turn.
            message = {
                "role": "assistant",
                "content": "OWNED NATIVE ANSWER" if len(calls) % 2 == 0 else f"<terminal>{tool_command}</terminal>",
            }
            reason = "stop"
        elif any(message.get("role") == "tool" for message in body.get("messages", [])):
            if final_release is not None:
                await final_release.wait()
            message = {"role": "assistant", "content": "OWNED NATIVE ANSWER"}
            reason = "stop"
        else:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "owned-write",
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "arguments": json.dumps(
                                tool_input if tool_input is not None else {"command": tool_command}
                            ),
                        },
                    }
                ],
            }
            reason = "tool_calls"
        result = {
            "id": "owned-response",
            "object": "chat.completion",
            "created": 1,
            "model": "owned-native",
            "choices": [{"index": 0, "finish_reason": reason, "message": message}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        }
        if body.get("stream"):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            delta = dict(message)
            if "tool_calls" in delta:
                delta["tool_calls"] = [{"index": index, **tool} for index, tool in enumerate(delta["tool_calls"])]
            for chunk in [
                {
                    **result,
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                },
                {
                    **result,
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
                },
            ]:
                await response.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            await response.write(b"data: [DONE]\n\n")
            await response.write_eof()
            return response
        return web.json_response(result)

    app = web.Application()
    app.router.add_get("/v1/models", models)
    app.router.add_post("/v1/chat/completions", completion)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    endpoint = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1"
    try:
        yield endpoint, calls
    finally:
        if final_release is not None:
            final_release.set()
        await runner.cleanup()


def config_root(home):
    return home / ".kollab-dev" / ".kollab"


def configure(home, endpoint):
    directory = config_root(home)
    directory.mkdir(parents=True)
    profile = {
        "provider": "openai",
        "model": "owned-native",
        "base_url": endpoint,
        "api_key": "owned-placeholder",
        "streaming": False,
        "supports_tools": True,
    }
    config = {
        "kollabor": {
            "llm": {
                "default_profile": "owned-native",
                "active_profile": "owned-native",
                "profiles": {"owned-native": profile},
            }
        },
        "plugins": {"hub": {"enabled": True}, "mcp": {"enabled": False}},
    }
    (directory / "config.json").write_text(json.dumps(config))


def test_source_checkout_config_fixture_uses_the_dev_runtime_root(tmp_path):
    configure(tmp_path, "http://127.0.0.1:1/v1")
    config = config_root(tmp_path) / "config.json"
    assert config.is_file()


def configure_acp(home, workspace, scenario="normal"):
    directory = config_root(home)
    directory.mkdir(parents=True)
    adapter = workspace / "owned_sdk_agent.py"
    adapter.write_text(SDK_AGENT)
    command = [sys.executable, str(adapter)]
    if scenario == "missing-executable":
        command = [str(workspace / "absent-owned-adapter")]
    profile = {
        "provider": "acp",
        "command": command,
        "workspace": str(workspace),
        "env": {"OWNED_ACP_SCENARIO": scenario},
    }
    config = {
        "kollabor": {
            "llm": {"default_profile": "owned-acp", "active_profile": "owned-acp", "profiles": {"owned-acp": profile}}
        },
        "plugins": {"hub": {"enabled": True}, "mcp": {"enabled": False}},
    }
    (directory / "config.json").write_text(json.dumps(config))


def hub_root(home):
    # One short socket root per test home: the channel default differs between a source
    # checkout and an installed build, and a developer's own agents live there.
    return Path("/tmp") / f"kollab-acp-it-{hashlib.sha256(os.fsencode(str(home))).hexdigest()[:8]}"


def owned_daemons(home, workspace):
    if os.name == "nt":
        presence_paths = config_root(home).glob("**/presence/*.json")
    else:
        # POSIX presence is colocated with the project-scoped socket runtime,
        # not stored under HOME.
        from kollabor_config.hub_paths import hub_project_socket_key

        presence_dir = hub_root(home) / hub_project_socket_key(workspace)
        presence_paths = presence_dir.glob("*.json")

    result = []
    for path in presence_paths:
        try:
            record = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        pid = int(record.get("pid") or 0)
        if process_alive(pid):
            result.append(record)
    return result


def process_alive(pid):
    try:
        process = psutil.Process(pid)
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


async def wait_no_daemons(home, workspace):
    async def wait():
        while owned_daemons(home, workspace):
            await asyncio.sleep(0.05)

    await asyncio.wait_for(wait(), 15)


@contextlib.asynccontextmanager
async def daemon_rpc(record, evidence_path):
    from kollabor_rpc import RpcClient, open_unix_connection_with_large_buffer

    reader, writer = await open_unix_connection_with_large_buffer(record["socket_path"])
    writer.write(
        (
            json.dumps({"action": "attach", "mode": "interactive", "client_id": "owned-native-input-proof"}) + "\n"
        ).encode()
    )
    await writer.drain()
    ack = json.loads(await asyncio.wait_for(reader.readline(), 5))
    assert ack["type"] == "attach_ack"
    rpc = RpcClient(writer)
    events = []

    async def read():
        while line := await reader.readline():
            message = json.loads(line)
            if message.get("action") == "rpc_reply":
                rpc.on_reply(message)
            else:
                events.append(message)

    task = asyncio.create_task(read())
    try:
        yield rpc, events
    finally:
        evidence_path.write_text(json.dumps(events, indent=2))
        rpc.close()
        writer.close()
        await writer.wait_closed()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_real_stdio_mixed_initialize_and_unknown_method_have_v2_shape(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    home.mkdir()
    workspace.mkdir()
    async with client(workspace, home) as connection:
        initialized = await connection.initialize()
        assert initialized["protocolVersion"] == 2
        assert "info" in initialized and "agentInfo" not in initialized
        assert "capabilities" in initialized and "agentCapabilities" not in initialized
        with pytest.raises(ProtocolFailure) as failure:
            await connection.rpc("not/a/method", {})
        assert failure.value.error["code"] == -32601
    assert connection.process.returncode == 0
    assert connection.bad_lines == []
    assert owned_daemons(home, workspace) == []


@pytest.mark.asyncio
async def test_real_stdio_invalid_session_and_workspace_never_spawn_daemon(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with client(workspace, home) as connection:
        with pytest.raises(ProtocolFailure) as failure:
            await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []})
        # The protocol router refuses any first request that is not initialize as an invalid request.
        assert failure.value.error["code"] == -32600
        await connection.initialize()
        for folder in ["relative-folder", str(workspace / "missing-folder")]:
            with pytest.raises(ProtocolFailure) as failure:
                await connection.rpc("session/new", {"cwd": folder, "mcpServers": []})
            assert failure.value.error["code"] == -32602
        with pytest.raises(ProtocolFailure) as failure:
            await connection.rpc(
                "session/prompt", {"sessionId": "not-owned", "prompt": [{"type": "text", "text": "refuse"}]}
            )
        assert failure.value.error["code"] == -32602
    assert owned_daemons(home, workspace) == []
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
async def test_new_session_registers_live_owned_daemon_in_project_scope(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with local_provider() as (endpoint, _calls):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as connection:
            await connection.initialize()
            session_id = (await connection.rpc(
                "session/new", {"cwd": str(workspace), "mcpServers": []}, timeout=120
            ))["sessionId"]
            await connection.set_config_option(session_id, "trust_all")
            records = owned_daemons(home, workspace)
            assert len(records) == 1
            assert process_alive(records[0]["pid"])
            assert Path(records[0]["socket_path"]).exists()


def test_windows_owned_daemon_lookup_finds_project_scoped_presence(tmp_path, monkeypatch):
    home, workspace = tmp_path / "home", tmp_path / "project"
    workspace.mkdir()
    presence = config_root(home) / "projects" / "encoded-project" / "hub" / "presence"
    presence.mkdir(parents=True)
    record = {"pid": 12345, "identity": "probe"}
    (presence / "probe.json").write_text(json.dumps(record))
    monkeypatch.setattr(sys.modules[__name__], "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(sys.modules[__name__], "process_alive", lambda _pid: True)
    assert owned_daemons(home, workspace) == [record]


@pytest.mark.asyncio
async def test_real_owned_native_prompt_permission_tools_restore_and_eof(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with local_provider() as (endpoint, calls):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as connection:
            await connection.initialize()
            opened = await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []})
            session_id = opened["sessionId"]
            assert len(owned_daemons(home, workspace)) == 1
            daemon_pid = owned_daemons(home, workspace)[0]["pid"]
            result = await connection.turn(
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": "Write owned.txt and report the result."}],
                },
            )
            assert_turn(connection, session_id, result, "end_turn")
            assert (workspace / "owned.txt").read_text() == "owned output"
            assert connection.permissions
            live_starts = v2_tool_starts(connection.updates)
            live_results = v2_tool_results(connection.updates)
            assert live_starts and live_results and v2_tool_content(connection.updates)
            live_tool_id = live_starts[0]["toolCallId"]
            assert connection.permissions[0]["subject"]["toolCall"]["toolCallId"] == live_tool_id
            assert any(
                update["update"].get("content", {}).get("text") == "OWNED NATIVE ANSWER"
                for update in connection.updates
                if update["update"]["sessionUpdate"] == "agent_message_chunk"
            )
            await connection.rpc("session/close", {"sessionId": session_id})
            await wait_no_daemons(home, workspace)
            assert not process_alive(daemon_pid)
            before = len(connection.updates)
            await connection.resume(session_id, workspace)
            resumed_pid = owned_daemons(home, workspace)[0]["pid"]
            assert len(connection.updates) == before
            await connection.resume(session_id, workspace, replay_from_start=True)
            assert len(connection.updates) > before
            start = v2_tool_starts(connection.updates[before:])[0]
            result = v2_tool_results(connection.updates[before:])[0]
            assert start["title"] == "terminal" and start["kind"] == "execute"
            assert start["rawInput"] == {"command": "printf 'owned output' > owned.txt"}
            assert result["toolCallId"] == start["toolCallId"] != "owned-write" and result["status"] == "completed"
            replay_tool_id = start["toolCallId"]
            await connection.rpc("session/close", {"sessionId": session_id})
            await wait_no_daemons(home, workspace)
            assert not process_alive(resumed_pid)
        await wait_no_daemons(home, workspace)
        async with client(workspace, home, "owned-native") as restored:
            await restored.initialize()
            await restored.resume(session_id, workspace, replay_from_start=True)
            restored_pid = owned_daemons(home, workspace)[0]["pid"]
            restored_start = v2_tool_starts(restored.updates)[0]
            restored_result = v2_tool_results(restored.updates)[0]
            assert restored_start["rawInput"] == {"command": "printf 'owned output' > owned.txt"}
            assert restored_result["status"] == "completed"
            assert restored_start["toolCallId"] == restored_result["toolCallId"] == replay_tool_id
            assert any(
                entry["update"].get("content", {}).get("text") == "OWNED NATIVE ANSWER"
                for entry in restored.updates
                if entry["update"]["sessionUpdate"] == "agent_message_chunk"
            )
            before = len(restored.updates)
            response = await restored.turn(
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": "Append another owned native tool turn."}],
                },
            )
            assert_turn(restored, session_id, response, "end_turn")
            new_start = v2_tool_starts(restored.updates[before:])[0]
            new_result = v2_tool_results(restored.updates[before:])[0]
            assert new_start["toolCallId"] == new_result["toolCallId"] != replay_tool_id
            assert restored.permissions[0]["subject"]["toolCall"]["toolCallId"] == new_start["toolCallId"]
        await wait_no_daemons(home, workspace)
        assert not process_alive(restored_pid)
        async with client(workspace, home, "owned-native") as continued:
            await continued.initialize()
            await continued.resume(session_id, workspace, replay_from_start=True)
            continued_pid = owned_daemons(home, workspace)[0]["pid"]
            assert len(v2_tool_starts(continued.updates)) == 2
            assert len(v2_tool_results(continued.updates)) == 2
            replayed_ids = [
                entry["toolCallId"] for entry in v2_tool_starts(continued.updates)
            ]
            assert len(set(replayed_ids)) == 2 and replayed_ids[0] == replay_tool_id
            assert (
                sum(
                    entry["update"].get("content", {}).get("text") == "OWNED NATIVE ANSWER"
                    for entry in continued.updates
                    if entry["update"]["sessionUpdate"] == "agent_message_chunk"
                )
                == 2
            )
        await wait_no_daemons(home, workspace)
        assert not process_alive(continued_pid) and len(calls) == 4
    assert connection.process.returncode == 0
    assert restored.process.returncode == 0 and continued.process.returncode == 0
    assert connection.bad_lines == [] and restored.bad_lines == [] and continued.bad_lines == []


@pytest.mark.asyncio
async def test_real_xml_terminal_source_id_reuse_is_unique_on_wire_and_in_history(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with local_provider(xml_terminal=True) as (endpoint, calls):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as connection:
            await connection.initialize()
            session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            daemon_pid = owned_daemons(home, workspace)[0]["pid"]
            for _ in range(2):
                result = await connection.turn(
                    {
                        "sessionId": session_id,
                        "prompt": [{"type": "text", "text": "Run the owned XML terminal fixture."}],
                    },
                )
                assert_turn(connection, session_id, result, "end_turn")
            live_ids = [card["toolCallId"] for card in v2_tool_starts(connection.updates)]
            assert len(set(live_ids)) == 2
            assert [card["toolCallId"] for card in v2_tool_results(connection.updates)] == live_ids
            permission_ids = [
                permission["subject"]["toolCall"]["toolCallId"]
                for permission in connection.permissions
            ]
            assert permission_ids == live_ids
            assert (workspace / "owned.txt").read_text() == "owned output"
            await connection.rpc("session/close", {"sessionId": session_id})
            await wait_no_daemons(home, workspace)
            assert not process_alive(daemon_pid)
        async with client(workspace, home, "owned-native") as restored:
            await restored.initialize()
            await restored.resume(session_id, workspace, replay_from_start=True)
            record = owned_daemons(home, workspace)[0]
            replayed = v2_tool_updates(restored.updates)
            replayed_ids = [card["toolCallId"] for card in v2_tool_starts(restored.updates)]
            assert len(set(replayed_ids)) == 2
            assert [card["toolCallId"] for card in v2_tool_results(restored.updates)] == replayed_ids
            before = len(restored.updates)
            await restored.resume(session_id, workspace, replay_from_start=True)
            assert v2_tool_updates(restored.updates[before:]) == replayed
            before = len(restored.updates)
            result = await restored.turn(
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": "Run another owned XML terminal fixture."}],
                },
            )
            assert_turn(restored, session_id, result, "end_turn")
            new = v2_tool_updates(restored.updates[before:])
            new_starts = v2_tool_starts(restored.updates[before:])
            new_results = v2_tool_results(restored.updates[before:])
            assert len(new_starts) == 1 and len(new_results) == 1
            assert new_starts[0]["toolCallId"] == new_results[0]["toolCallId"]
            assert new_starts[0]["toolCallId"] not in live_ids + replayed_ids
            assert restored.permissions[0]["subject"]["toolCall"]["toolCallId"] == new_starts[0]["toolCallId"]
            async with daemon_rpc(record, tmp_path / "xml-source-events.json") as (rpc, _):
                snapshot = await rpc.call("state.get_conversation")
            source_ids = [
                tool["id"]
                for message in snapshot["messages"]
                for tool in (message.get("metadata") or {}).get("xml_tool_calls", [])
            ]
            # History keeps the first id and gives each reuse a unique suffix, so replay can tell them apart.
            assert source_ids[0] == "terminal_0" and len(set(source_ids)) == 3
            assert all(source_id.startswith("terminal_0_") for source_id in source_ids[1:])
            (tmp_path / "xml-source-id-proof.json").write_text(
                json.dumps(
                    {
                        "source_ids": source_ids,
                        "live_ids": live_ids,
                        "replayed_ids": replayed_ids,
                        "new_id": new[0]["toolCallId"],
                        "native_conversation_id": snapshot["session_id"],
                    },
                    indent=2,
                )
            )
        await wait_no_daemons(home, workspace)
        assert not process_alive(record["pid"]) and len(calls) == 6
    assert connection.bad_lines == [] and restored.bad_lines == []
    assert connection.process.returncode == restored.process.returncode == 0


@pytest.mark.asyncio
async def test_real_native_file_edit_diff_is_retained_after_restore(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    target = workspace / "owned.txt"
    target.write_text("before")
    arguments = {"file": "owned.txt", "find": "before", "replace": "after"}
    async with local_provider(tool_name="file_edit", tool_input=arguments) as (endpoint, _):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as connection:
            await connection.initialize()
            session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            response = await connection.turn(
                {"sessionId": session_id, "prompt": [{"type": "text", "text": "Make the owned file edit."}]},
            )
            assert_turn(connection, session_id, response, "end_turn")
            assert target.read_text() == "after"
            start = v2_tool_starts(connection.updates)[0]
            assert start["kind"] == "edit"
            diff = next(
                chunk["content"] for chunk in v2_tool_content(connection.updates)
                if chunk["content"]["type"] == "diff"
            )
            assert diff["changes"] == [{"operation": "modify", "path": str(target)}]
            assert "+after" in diff["patch"]["text"] and "-before" in diff["patch"]["text"]
            await connection.rpc("session/close", {"sessionId": session_id})
            await wait_no_daemons(home, workspace)
            before = len(connection.updates)
            await connection.resume(session_id, workspace, replay_from_start=True)
            restored_start = v2_tool_starts(connection.updates[before:])[0]
            restored_result = v2_tool_results(connection.updates[before:])[0]
            restored_diff = next(
                chunk["content"] for chunk in v2_tool_content(connection.updates[before:])
                if chunk["content"]["type"] == "diff"
            )
            assert restored_start["kind"] == "edit" and restored_start["rawInput"] == arguments
            assert restored_result["status"] == "completed"
            assert restored_diff["changes"] == [{"operation": "modify", "path": str(target)}]
        await wait_no_daemons(home, workspace)
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
async def test_attached_queued_cancel_and_eof_preserve_the_other_client_turn(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    release = asyncio.Event()
    async with local_provider(release) as (endpoint, calls):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as owner:
            await owner.initialize()
            opened = await owner.rpc("session/new", {"cwd": str(workspace), "mcpServers": []})
            own_id = opened["sessionId"]
            own_prompt = asyncio.create_task(
                owner.turn(
                    {"sessionId": own_id, "prompt": [{"type": "text", "text": "Write the owned file and report."}]},
                )
            )

            async def second_request():
                while len(calls) < 2:
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(second_request(), 10)
            daemon_pid = owned_daemons(home, workspace)[0]["pid"]
            async with client(workspace, home, attach=f"acp-{own_id[:8]}") as attached:
                initialized = await attached.initialize()
                assert initialized["protocolVersion"] == 2
                opened = await attached.rpc("session/new", {"cwd": str(workspace), "mcpServers": []})
                attached_id = opened["sessionId"]
                assert opened.get("configOptions", []) == []
                with pytest.raises(ProtocolFailure) as failure:
                    await attached.set_config_option(attached_id, "trust_all")
                assert failure.value.error["code"] == -32602
                queued = asyncio.create_task(
                    attached.turn(
                        {
                            "sessionId": attached_id,
                            "prompt": [{"type": "text", "text": "This queued request must not run."}],
                        },
                    )
                )
                await asyncio.sleep(0.05)
                await attached._write(
                    {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": attached_id}}
                )
                with pytest.raises(ProtocolFailure) as failure:  # it never got into the conversation
                    await asyncio.wait_for(queued, 5)
                assert failure.value.error["code"] == -32800
                assert attached.updates == []
                assert not own_prompt.done()
                assert psutil.pid_exists(daemon_pid)
            assert psutil.pid_exists(daemon_pid)
            release.set()
            assert_turn(owner, own_id, await own_prompt, "end_turn")
            assert (workspace / "owned.txt").read_text() == "owned output"
        await wait_no_daemons(home, workspace)
    assert owner.bad_lines == [] and attached.bad_lines == []


@pytest.mark.asyncio
async def test_queued_acp_cancel_preserves_native_state_rpc_owner(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    release = asyncio.Event()
    async with local_provider(release) as (endpoint, calls):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as owner:
            await owner.initialize()
            own_id = (await owner.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            await owner.set_config_option(own_id, "trust_all")
            record = owned_daemons(home, workspace)[0]
            async with daemon_rpc(record, tmp_path / "native-rpc-events.json") as (rpc, events):
                admission = await rpc.call(
                    "state.send_message", {"message": "Run the owned native turn.", "request_id": "owned-native-input"}
                )
                assert admission["accepted"]

                async def native_waiting():
                    while len(calls) < 2:
                        await asyncio.sleep(0.01)

                await asyncio.wait_for(native_waiting(), 10)
                async with client(workspace, home, attach=f"acp-{own_id[:8]}") as attached:
                    await attached.initialize()
                    attached_id = (await attached.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))[
                        "sessionId"
                    ]
                    queued = asyncio.create_task(
                        attached.turn(
                            {
                                "sessionId": attached_id,
                                "prompt": [{"type": "text", "text": "This queued ACP input must not run."}],
                            },
                        )
                    )
                    await asyncio.sleep(0.05)
                    await attached._write(
                        {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": attached_id}}
                    )
                    with pytest.raises(ProtocolFailure) as failure:
                        await asyncio.wait_for(queued, 5)
                    assert failure.value.error["code"] == -32800
                    assert (await rpc.call("state.get_processing_state"))["is_processing"] is True
                    assert len(calls) == 2 and process_alive(record["pid"])
                assert process_alive(record["pid"])
                release.set()

                async def native_finished():
                    while not any(event.get("type") == "turn_complete" and not event.get("queued") for event in events):
                        await asyncio.sleep(0.01)

                await asyncio.wait_for(native_finished(), 10)
                native_completions = [
                    event for event in events if event.get("type") == "turn_complete" and not event.get("queued")
                ]
                assert len(native_completions) == 1
                queued_completions = [
                    event for event in events if event.get("type") == "turn_complete" and event.get("queued")
                ]
                assert len(queued_completions) == 1 and queued_completions[0]["input_source"] == "acp_client"
                assert len(calls) == 2 and (workspace / "owned.txt").read_text() == "owned output"
        await wait_no_daemons(home, workspace)
    assert owner.bad_lines == [] and attached.bad_lines == []


@pytest.mark.asyncio
async def test_attached_native_permission_never_offers_always_and_eof_preserves_owner(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with local_provider() as (endpoint, _):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as owner:
            await owner.initialize()
            own_id = (await owner.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            daemon_pid = owned_daemons(home, workspace)[0]["pid"]
            sibling = tmp_path / "sibling"
            sibling.mkdir()
            async with client(sibling, home, attach=f"acp-{own_id[:8]}") as wrong_folder:
                await wrong_folder.initialize()
                with pytest.raises(ProtocolFailure) as failure:
                    await wrong_folder.rpc("session/new", {"cwd": str(sibling), "mcpServers": []})
                assert failure.value.error["code"] == -32602
            assert process_alive(daemon_pid) and wrong_folder.bad_lines == []
            async with client(workspace, home, attach=f"acp-{own_id[:8]}") as attached:
                await attached.initialize()
                attached_id = (
                    await attached.rpc(
                        "session/new",
                        {
                            "cwd": str(workspace),
                            "mcpServers": [
                                {
                                    "name": "owned-ignored-server",
                                    "command": "never-owned-command",
                                    "args": [],
                                    "env": [],
                                }
                            ],
                        },
                    )
                )["sessionId"]
                with pytest.raises(ProtocolFailure) as failure:
                    await attached.rpc("session/new", {"cwd": str(workspace), "mcpServers": []})
                assert failure.value.error["code"] == -32602
                result = await attached.turn(
                    {"sessionId": attached_id, "prompt": [{"type": "text", "text": "Run the owned terminal command."}]},
                )
                assert_turn(attached, attached_id, result, "end_turn")
                assert attached.permissions
                assert {option["kind"] for prompt in attached.permissions for option in prompt["options"]} == {
                    "allow_once",
                    "reject_once",
                }
            assert psutil.pid_exists(daemon_pid)
        await wait_no_daemons(home, workspace)
    assert owner.bad_lines == [] and attached.bad_lines == []
    assert "owned-ignored-server" in attached.stderr.result().decode()


@pytest.mark.asyncio
@pytest.mark.parametrize("termination", ["cancel", "eof"])
async def test_active_native_cancel_stops_owned_tool_children(tmp_path, termination):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    command = "touch owned-started; sleep 30; printf forbidden > forbidden-after-cancel.txt"
    async with local_provider(tool_command=command) as (endpoint, _):
        configure(home, endpoint)
        async with client(workspace, home, "owned-native") as connection:
            await connection.initialize()
            session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            prompt = asyncio.create_task(
                connection.turn(
                    {"sessionId": session_id, "prompt": [{"type": "text", "text": "Run the owned blocking tool."}]},
                )
            )

            async def started():
                while not (workspace / "owned-started").exists():
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(started(), 10)
            daemon_pid = owned_daemons(home, workspace)[0]["pid"]
            tool_processes = []
            for proc in psutil.Process(daemon_pid).children(recursive=True):
                with contextlib.suppress(psutil.NoSuchProcess):
                    if "owned-started" in " ".join(proc.cmdline()):
                        tool_processes.append(proc)
            assert tool_processes
            tool_pids = {proc.pid for proc in tool_processes}
            for proc in tool_processes:
                tool_pids.update(child.pid for child in proc.children(recursive=True))
            if termination == "cancel":
                await connection._write(
                    {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
                )
                result = await asyncio.wait_for(prompt, 5)
                assert_turn(connection, session_id, result, "cancelled")
            else:
                await connection.close()
                prompt.cancel()
                await asyncio.gather(prompt, return_exceptions=True)

            async def stopped():
                while any(process_alive(pid) for pid in tool_pids):
                    await asyncio.sleep(0.05)

            await asyncio.wait_for(stopped(), 10)
            assert not (workspace / "forbidden-after-cancel.txt").exists()
        await wait_no_daemons(home, workspace)
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
async def test_real_stdio_keeps_python_print_and_fd_write_off_protocol(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    async with client(workspace, tmp_path / "home", startup_noise=True) as connection:
        result = await connection.initialize()
        assert result["protocolVersion"] == 2
    stderr = connection.stderr.result().decode()
    assert "OWNED stray Python print" in stderr and "OWNED stray descriptor write" in stderr
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["normal", "reuse-tool-id"])
async def test_real_sdk_harness_opaque_permission_diff_cards_and_restore(tmp_path, scenario):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace, scenario)
    async with client(workspace, home, "owned-acp") as connection:
        await connection.initialize()
        session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
        adapter_pid = int((workspace / "owned-adapter-pid.txt").read_text())
        response = await connection.turn(
            {"sessionId": session_id, "prompt": [{"type": "text", "text": "Make the owned SDK edit."}]},
        )
        assert_turn(connection, session_id, response, "end_turn")
        assert (workspace / "vendor.txt").read_text() == "after"
        assert connection.permissions[0]["options"][0]["optionId"] == "vendor-once"
        starts = v2_tool_starts(connection.updates)
        results = v2_tool_results(connection.updates)
        chunks = v2_tool_content(connection.updates)
        assert len(starts) == len(results) == 1 and len(chunks) == 2
        record = owned_daemons(home, workspace)[0]
        async with daemon_rpc(record, tmp_path / "initial-sdk-source-events.json") as (rpc, _):
            snapshot = await rpc.call("state.get_conversation")
        original_ids = [
            tool["id"]
            for message in snapshot["messages"]
            if (message.get("metadata") or {}).get("provider") == "acp"
            for tool in (message.get("metadata") or {}).get("tool_calls", [])
        ]
        assert len(original_ids) == 1
        assert starts[0]["toolCallId"] == results[0]["toolCallId"] != original_ids[0]
        assert connection.permissions[0]["subject"]["toolCall"]["toolCallId"] == starts[0]["toolCallId"]
        assert starts[0]["title"] == "Owned vendor edit" and starts[0]["kind"] == "edit"
        assert starts[0]["rawInput"] == {"path": "vendor.txt", "content": "after"}
        assert results[0]["title"] == "Owned vendor edited" and results[0]["status"] == "completed"
        assert results[0]["rawOutput"] == {"message": "edited"}
        diff = next(chunk["content"] for chunk in chunks if chunk["content"]["type"] == "diff")
        assert diff["changes"] == [{"operation": "modify", "path": str((workspace / "vendor.txt").resolve())}]
        assert "+after" in diff["patch"]["text"] and "-before" in diff["patch"]["text"]
        assert NO_FINAL_NEWLINE_DIFF in diff["patch"]["text"]
        cards = v2_tool_updates(connection.updates)
        await connection.rpc("session/close", {"sessionId": session_id})
        await wait_no_daemons(home, workspace)
        assert not process_alive(adapter_pid)
        before = len(connection.updates)
        await connection.resume(session_id, workspace)
        resumed_pid = int((workspace / "owned-adapter-pid.txt").read_text())
        assert len(connection.updates) == before
        await connection.resume(session_id, workspace, replay_from_start=True)
        restored = v2_tool_updates(connection.updates[before:])
        assert [tool_card_body(card) for card in restored] == [tool_card_body(card) for card in cards]
        assert restored[0]["toolCallId"] == restored[1]["toolCallId"]
        before = len(connection.updates)
        await connection.resume(session_id, workspace, replay_from_start=True)
        repeated = v2_tool_updates(connection.updates[before:])
        assert repeated == restored
        before = len(connection.updates)
        response = await connection.turn(
            {"sessionId": session_id, "prompt": [{"type": "text", "text": "Repeat the owned SDK edit."}]},
        )
        assert_turn(connection, session_id, response, "end_turn")
        new_starts = v2_tool_starts(connection.updates[before:])
        new_results = v2_tool_results(connection.updates[before:])
        new_cards = v2_tool_updates(connection.updates[before:])
        assert len(new_starts) == len(new_results) == 1
        assert new_starts[0]["toolCallId"] == new_results[0]["toolCallId"]
        assert new_starts[0]["toolCallId"] not in {card["toolCallId"] for card in cards + restored}
        assert connection.permissions[-1]["subject"]["toolCall"]["toolCallId"] == new_starts[0]["toolCallId"]
        record = owned_daemons(home, workspace)[0]
        async with daemon_rpc(record, tmp_path / "continued-sdk-source-events.json") as (rpc, _):
            snapshot = await rpc.call("state.get_conversation")
        continued_ids = [
            tool["id"]
            for message in snapshot["messages"]
            if (message.get("metadata") or {}).get("provider") == "acp"
            for tool in (message.get("metadata") or {}).get("tool_calls", [])
        ]
        assert len(continued_ids) == 2 and continued_ids[0] == original_ids[0]
        assert new_cards[0]["toolCallId"] != continued_ids[1]
        if scenario == "normal":
            assert len(set(continued_ids)) == 2
        else:
            assert continued_ids == ["owned-vendor-edit"] * 2
        (tmp_path / "sdk-source-id-proof.json").write_text(
            json.dumps(
                {
                    "scenario": scenario,
                    "original_ids": continued_ids,
                    "live_id": starts[0]["toolCallId"],
                    "replay_id": v2_tool_starts(restored)[0]["toolCallId"],
                    "new_live_id": new_starts[0]["toolCallId"],
                },
                indent=2,
            )
        )
    await wait_no_daemons(home, workspace)
    assert not process_alive(resumed_pid)
    assert "resume" in (workspace / "owned-session-methods.txt").read_text().splitlines()
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
async def test_real_sdk_active_cancel_partial_history_survives_close_and_reopen(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace, "wait-cancel")
    async with client(workspace, home, "owned-acp") as connection:
        await connection.initialize()
        session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
        daemon_pid = owned_daemons(home, workspace)[0]["pid"]
        adapter_pid = int((workspace / "owned-adapter-pid.txt").read_text())
        prompt = asyncio.create_task(
            connection.turn(
                {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": "Start the owned SDK tool and wait for cancellation."}],
                },
            )
        )

        async def partial_visible():
            while not any(
                entry["update"].get("content", {}).get("text") == "OWNED SDK PARTIAL"
                for entry in connection.updates
                if entry["update"]["sessionUpdate"] == "agent_message_chunk"
            ):
                await asyncio.sleep(0.01)

        await asyncio.wait_for(partial_visible(), 10)
        assert not prompt.done()
        live_cards = v2_tool_updates(connection.updates)
        assert [card["status"] for card in v2_tool_starts(live_cards)] == ["pending", "in_progress"]
        assert v2_tool_starts(live_cards)[1]["rawOutput"] == 0
        live_content = v2_tool_content(live_cards)
        assert [chunk["content"]["type"] for chunk in live_content] == ["content", "diff"]
        assert live_content[0]["content"]["content"]["text"] == "waiting"
        assert live_content[1]["content"]["changes"] == [
            {"operation": "modify", "path": str((workspace / "vendor.txt").resolve())}
        ]
        assert "+after" in live_content[1]["content"]["patch"]["text"]
        assert "-before" in live_content[1]["content"]["patch"]["text"]
        assert NO_FINAL_NEWLINE_DIFF in live_content[1]["content"]["patch"]["text"]
        await connection._write({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}})
        assert_turn(connection, session_id, await asyncio.wait_for(prompt, 15), "cancelled")
        assert (workspace / "owned-observed-sdk-cancel.txt").read_text() == "cancelled"
        assert not (workspace / "vendor.txt").exists()
        await connection.rpc("session/close", {"sessionId": session_id})
        await wait_no_daemons(home, workspace)
        assert not process_alive(daemon_pid) and not process_alive(adapter_pid)
        assert all(
            not process_alive(int(pid)) for pid in (workspace / "owned-adapter-pids.txt").read_text().splitlines()
        )

    async with client(workspace, home, "owned-acp") as restored:
        await restored.initialize()
        await restored.resume(session_id, workspace, replay_from_start=True)
        restored_cards = v2_tool_updates(restored.updates)
        assert [tool_card_body(card) for card in restored_cards] == [tool_card_body(card) for card in live_cards]
        assert len({card["toolCallId"] for card in restored_cards}) == 1
        assert [
            entry["update"]["content"]["text"]
            for entry in restored.updates
            if entry["update"]["sessionUpdate"] == "agent_message_chunk"
        ] == ["OWNED SDK PARTIAL"]
        record = owned_daemons(home, workspace)[0]
        async with daemon_rpc(record, tmp_path / "stopped-rpc-events.json") as (rpc, _):
            snapshot = await rpc.call("state.get_conversation")
        stopped = [
            message
            for message in snapshot["messages"]
            if message["role"] == "assistant" and (message.get("metadata") or {}).get("stop_reason") == "cancelled"
        ]
        assert len(stopped) == 1 and stopped[0]["content"] == "OWNED SDK PARTIAL"
        metadata = stopped[0]["metadata"]
        assert metadata["provider"] == "acp"
        saved_cards = [
            SessionNotification.model_validate(
                {"sessionId": session_id, "update": update["payload"]}
            ).update.model_dump(by_alias=True, exclude_none=True)
            for update in metadata["acp_updates"]
            if update.get("kind") in {"tool_call", "tool_call_update"}
        ]
        assert [card["sessionUpdate"] for card in saved_cards] == ["tool_call", "tool_call_update"]
        assert saved_cards[0]["status"] == "pending"
        assert saved_cards[0]["rawInput"] == {"path": "vendor.txt", "content": "after"}
        assert saved_cards[1]["status"] == "in_progress" and saved_cards[1]["rawOutput"] == 0
        assert saved_cards[1]["content"] == [
            {"type": "content", "content": {"type": "text", "text": "waiting"}},
            {
                "type": "diff",
                "path": str((workspace / "vendor.txt").resolve()),
                "oldText": "before",
                "newText": "after",
            },
        ]
        assert [card["toolCallId"] for card in saved_cards] == [
            metadata["tool_calls"][0]["metadata"]["acp"]["toolCallId"]
        ] * len(saved_cards)
        original_id = metadata["tool_calls"][0]["id"]
        assert all(card["toolCallId"] == original_id for card in saved_cards)
        assert original_id == metadata["tool_calls"][0]["metadata"]["acp"]["toolCallId"]
        assert original_id != live_cards[0]["toolCallId"]
        assert metadata["tool_calls"][0]["metadata"]["acp"]["status"] == "in_progress"
        (tmp_path / "stopped-parent.json").write_text(json.dumps(metadata, indent=2))
    await wait_no_daemons(home, workspace)
    assert not process_alive(record["pid"])
    assert all(not process_alive(int(pid)) for pid in (workspace / "owned-adapter-pids.txt").read_text().splitlines())
    assert connection.bad_lines == [] and restored.bad_lines == []
    assert connection.process.returncode == 0 and restored.process.returncode == 0


@pytest.mark.asyncio
async def test_real_sdk_attached_harness_permission_filters_always_and_detaches(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace)
    async with client(workspace, home, "owned-acp") as owner:
        await owner.initialize()
        own_id = (await owner.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
        daemon_pid = owned_daemons(home, workspace)[0]["pid"]
        adapter_pid = int((workspace / "owned-adapter-pid.txt").read_text())
        async with client(workspace, home, attach=f"acp-{own_id[:8]}") as attached:
            await attached.initialize()
            attached_id = (await attached.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
            result = await attached.turn(
                {"sessionId": attached_id, "prompt": [{"type": "text", "text": "Make this attached SDK edit."}]},
            )
            assert_turn(attached, attached_id, result, "end_turn")
            assert {option["optionId"] for request in attached.permissions for option in request["options"]} == {
                "vendor-once",
                "vendor-deny",
            }
        assert process_alive(daemon_pid) and process_alive(adapter_pid)
        assert (workspace / "vendor.txt").read_text() == "after"
    await wait_no_daemons(home, workspace)
    assert not process_alive(adapter_pid)
    assert owner.bad_lines == [] and attached.bad_lines == []


@pytest.mark.asyncio
@pytest.mark.parametrize("choice, stop_reason", [("vendor-deny", "end_turn"), ("once", "cancelled")])
async def test_real_sdk_harness_denied_or_nonoffered_choice_never_writes(tmp_path, choice, stop_reason):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace)
    async with client(workspace, home, "owned-acp", permission_choice=choice) as connection:
        await connection.initialize()
        session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
        response = await connection.turn(
            {"sessionId": session_id, "prompt": [{"type": "text", "text": "This edit must be refused."}]},
            timeout=10,
        )
        assert_turn(connection, session_id, response, stop_reason)
        assert not (workspace / "vendor.txt").exists()
        assert connection.permissions
    await wait_no_daemons(home, workspace)
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario, guidance",
    [("startup-auth", "authentication required"), ("missing-executable", "Install the ACP adapter")],
)
async def test_real_stdio_startup_error_has_guidance_and_no_owned_daemon(tmp_path, scenario, guidance):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace, scenario)
    async with client(workspace, home, "owned-acp") as connection:
        await connection.initialize()
        with pytest.raises(ProtocolFailure) as failure:
            await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}, timeout=15)
        assert failure.value.error["code"] == -32603
        assert guidance.lower() in json.dumps(failure.value.error).lower()
        await wait_no_daemons(home, workspace)
        if scenario == "startup-auth":
            assert not process_alive(int((workspace / "owned-adapter-pid.txt").read_text()))
        else:
            assert not (workspace / "owned-adapter-pid.txt").exists()
    assert connection.bad_lines == [] and connection.process.returncode == 0


@pytest.mark.asyncio
async def test_real_sdk_harness_expired_login_fails_prompt_without_output(tmp_path):
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    workspace.mkdir()
    configure_acp(home, workspace, "prompt-auth")
    async with client(workspace, home, "owned-acp") as connection:
        await connection.initialize()
        session_id = (await connection.rpc("session/new", {"cwd": str(workspace), "mcpServers": []}))["sessionId"]
        response = await connection.turn(
            {"sessionId": session_id, "prompt": [{"type": "text", "text": "The login has expired."}]},
            timeout=15,
        )
        # The prompt was accepted before the login failed, so the reason arrives as text and an error state.
        assert_turn(connection, session_id, response, "error")
        assert "authentication required" in json.dumps(connection.updates).lower()
        assert not (workspace / "vendor.txt").exists()
    await wait_no_daemons(home, workspace)
    assert connection.bad_lines == [] and connection.process.returncode == 0
