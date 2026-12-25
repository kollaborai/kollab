"""An MCP server that does not start says why, in words for a person (#3374)."""

import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration, MCPServerConnection
from kollabor_events.models import EventType

SECRET = "sk-only-for-the-server"


def _python(tmp_path, source: str) -> str:
    server = tmp_path / "server.py"
    server.write_text(source, encoding="utf-8")
    return subprocess.list2cmdline([sys.executable, "-u", str(server)])


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Connect one server as the web UI does, and return the reason that comes back."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("KOLLAB_NO_MCP", raising=False)

    async def run(command: str, settings: dict, workspace) -> str:
        integration = MCPIntegration(workspace=workspace)
        integration.session_servers["memory"] = {
            "type": "stdio", "command": command, "enabled": True, "env": {"TOKEN": SECRET}, **settings,
        }
        try:
            summary = await integration.reload_mcp_servers()
        finally:
            await integration.shutdown()
        assert summary["failed_servers"] == (["memory"] if summary["failed_reasons"] else [])
        return summary["failed_reasons"].get("memory", "")

    return lambda command, settings={}, workspace=tmp_path: asyncio.run(run(command, settings, workspace))


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        (
            "npx-missing-here/npx -y server-memory",
            "This computer is missing npx or a program that it needs. npx is part of Node.js.",
        ),
        ("nowhere/my-server --stdio", "This computer is missing my-server or a program that it needs."),
    ],
)
def test_a_missing_program_is_named(start, command, reason):
    assert start(command) == reason


@pytest.mark.skipif(os.name == "nt", reason="Windows has no execute permission")
@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        (0o644, "This computer does not let Kollab run the program my-server."),
        (0o755, "Its program could not be started: Exec format error."),  # no program for this computer
    ],
)
def test_a_program_that_cannot_run_says_why(start, tmp_path, mode, reason):
    program = tmp_path / "my-server"
    program.write_text("not a program", encoding="utf-8")
    program.chmod(mode)
    assert start(str(program)) == reason


@pytest.mark.skipif(os.name == "nt", reason="Windows names the reason in its own way")
def test_a_folder_in_place_of_a_program_is_named(start):
    assert start("/") == "This computer does not let Kollab run the program /."


@pytest.mark.parametrize("settings", [{}, {"args": ["one"]}])
@pytest.mark.parametrize("command", ["my-server '--name", "my-server --name\\"])
def test_a_command_that_is_cut_off_says_so(start, command, settings):
    assert start(command, settings) == "Its command is cut off: a quote is not closed, or it ends with a backslash."


@pytest.mark.skipif(os.name == "nt", reason="Windows does not read a script's first line")
def test_a_script_whose_own_program_is_missing_is_not_called_missing_itself(start, tmp_path):
    script = tmp_path / "my-server"
    script.write_text("#!/nowhere/node\n", encoding="utf-8")
    script.chmod(0o755)
    assert start(str(script)) == "This computer is missing my-server or a program that it needs."


def test_a_missing_folder_is_not_taken_for_a_missing_program(start, tmp_path):
    reason = start(subprocess.list2cmdline([sys.executable]), workspace=tmp_path / "gone")
    assert reason == "The folder it starts in is missing or cannot be opened."


def test_a_server_that_stops_for_a_missing_program_says_what_it_mostly_is(start, tmp_path):
    # `npx` can be there while the Node.js it runs on is gone: a shell then ends with 127.
    reason = start(_python(tmp_path, "raise SystemExit(127)\n"))
    assert reason == (
        "It stopped while it was starting (exit code 127). Mostly that means that a program it needs is missing."
    )


def test_a_server_that_stops_names_the_exit_code_and_no_output(start, tmp_path):
    reason = start(_python(tmp_path, "import os, sys\nsys.exit('Traceback: bad token ' + os.environ['TOKEN'])\n"))
    assert reason == "It stopped while it was starting (exit code 1)."


def test_a_server_that_refuses_keeps_its_message_out(start, tmp_path):
    reason = start(_python(tmp_path, (
        "import json, os, sys\n"
        "for line in sys.stdin:\n"
        " request = json.loads(line)\n"
        " if 'id' not in request: continue\n"
        " error = {'code': -32601, 'message': 'Method not found'} if request['method'] == 'server/discover' "
        "else {'code': 1, 'message': 'bad token ' + os.environ['TOKEN']}\n"
        " print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'error': error}), flush=True)\n"
        " if request['method'] == 'initialize': break\n"
        "sys.stdin.read()\n"
    )))
    assert reason == "It answered the start with an error."


def test_a_silent_server_names_the_wait():
    async def run():
        connection = MCPServerConnection("memory", "unused", startup_timeout=0)
        connection._ready = asyncio.get_running_loop().create_future()
        assert not await connection.initialize()
        return connection.start_error

    assert asyncio.run(run()) == "It gave no answer when it started. Kollab waits up to 0 seconds."


@pytest.mark.usefixtures("start")  # for its home folder
def test_a_start_that_is_cancelled_says_so(tmp_path, monkeypatch):
    """Stop in the chat ends the start of the servers too: of the one that starts now, and of the next ones."""
    integration = MCPIntegration(workspace=tmp_path)
    for name in ("memory", "notes"):
        command = _python(tmp_path, "import sys\nsys.stdin.read()\n")
        integration.session_servers[name] = {"type": "stdio", "command": command, "enabled": True}

    async def stopped(connection):
        await integration.cancel_active_connections()
        return False

    async def run() -> dict:
        try:
            return (await integration.reload_mcp_servers())["failed_reasons"]
        finally:
            await integration.shutdown()

    monkeypatch.setattr(MCPServerConnection, "connect", stopped)
    assert asyncio.run(run()) == {"memory": "The start was cancelled.", "notes": "The start was cancelled."}


@pytest.mark.parametrize(
    "settings",
    [
        {"command": ""}, {"command": None}, {"type": None},
        {"command": "''"}, {"command": "'' --stdio"}, {"command": "' '"}, {"command": "''", "args": ["--stdio"]},
    ],
)
def test_settings_without_a_program_to_start_say_so(start, settings):
    assert start("server", settings) == "Its settings do not name a program that Kollab can start."


def test_http_settings_without_a_url_say_so(start):
    assert start("server", {"type": "http"}) == "Its settings do not name a valid server URL."


@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        ({"args": "--stdio"}, "Its arguments are not a list of texts."),
        ({"args": ["--port", 8080]}, "Its arguments are not a list of texts."),
        ({"args": None}, "Its arguments are not a list of texts."),
        ({"env": ["TOKEN=secret"]}, "Its environment variables are not names with values."),
        ({"env": "TOKEN=secret"}, "Its environment variables are not names with values."),
        ({"env": None}, "Its environment variables are not names with values."),
    ],
)
def test_a_program_whose_settings_cannot_be_used_is_not_started(start, tmp_path, settings, reason):
    """The program is there; without its arguments or variables it would run as something that nobody configured."""
    started = tmp_path / "started"
    program = _python(tmp_path, f"open({str(started)!r}, 'w').close()\n")
    assert start(program, settings) == reason
    assert not started.exists()


def _lists(tmp_path, tools) -> str:
    """A server that starts as it should and then answers the question for its tools with this."""
    result = tools.get("result")
    valid = (isinstance(result, dict) and isinstance(result.get("tools"), list)) or (
        isinstance(tools.get("error"), dict) and tools["error"].get("code") == -32601
    )
    return _python(tmp_path, (
        "import json, sys\n"
        "initialize = {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}}, "
        "'serverInfo': {'name': 'fixture', 'version': '1'}}\n"
        f"answers = {{'server/discover': {{'error': {{'code': -32601, 'message': 'Method not found'}}}}, "
        f"'initialize': {{'result': initialize}}, 'tools/list': {tools!r}}}\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if 'id' in request:\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], **answers[request['method']]}), flush=True)\n"
        f"        if request['method'] == 'tools/list' and {not valid!r}: sys.exit(0)\n"
    ))


@pytest.mark.parametrize(
    "answer",
    [
        {"result": {"tools": [{"name": "remember", "inputSchema": {"type": "object"}}]}},
        {"result": {"tools": []}},
        {"error": {"code": -32601, "message": "Method not found"}},  # it offers something else than tools
    ],
)
def test_a_server_that_starts_has_no_reason(start, tmp_path, answer):
    assert start(_lists(tmp_path, answer)) == ""


@pytest.mark.parametrize(
    "answer",
    [
        *({"result": odd} for odd in (None, [], {}, SECRET, 7, [SECRET])),
        *({"result": {"tools": odd}} for odd in (None, {}, SECRET, 7, {"name": SECRET})),
        {"error": {"code": 1, "message": SECRET}},
    ],
)
def test_a_server_that_lists_no_tools_says_so_and_ends(start, tmp_path, answer):
    assert start(_lists(tmp_path, answer)) == "It started, but did not list its tools."


@pytest.mark.usefixtures("start")  # for its home folder
@pytest.mark.parametrize(
    ("answer", "last"),
    [
        ({"result": {"tools": []}}, EventType.MCP_SERVER_CONNECTED),
        ({"result": {}}, EventType.MCP_SERVER_ERROR),
        ({"error": {"code": 1, "message": SECRET}}, EventType.MCP_SERVER_ERROR),
    ],
)
def test_a_server_counts_as_connected_only_when_it_listed_its_tools(tmp_path, answer, last):
    """The status bar of the terminal app follows these events."""
    bus = SimpleNamespace(emit_with_hooks=AsyncMock(), get_service=lambda name: None, config={})
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    integration.session_servers["memory"] = {"type": "stdio", "command": _lists(tmp_path, answer), "enabled": True}

    async def run() -> list:
        try:
            await integration.reload_mcp_servers()
            return list(bus.emit_with_hooks.await_args_list)
        finally:
            await integration.shutdown()

    calls = asyncio.run(run())
    assert [call.args[0] for call in calls if call.args[1].get("server_name")] == [EventType.MCP_SERVER_CONNECT, last]
    assert SECRET not in str(calls)


@pytest.mark.usefixtures("start")  # for its home folder
@pytest.mark.skipif(os.name != "posix", reason="Uses ordinary POSIX process termination")
@pytest.mark.parametrize("dies", ["memory", "notes"])
def test_a_server_that_stops_right_after_its_start_says_so(tmp_path, dies):
    """`notes` is announced as connected: either it stops at that moment, or `memory` does, which started before it."""
    integration = MCPIntegration(workspace=tmp_path)
    command = _lists(tmp_path, {"result": {"tools": [{"name": "remember", "inputSchema": {"type": "object"}}]}})
    for name in ("memory", "notes"):
        integration.session_servers[name] = {"type": "stdio", "command": command, "enabled": True}
    events = []

    async def emit(event, data, **_):
        events.append((event, data.get("server_name")))
        if event is EventType.MCP_SERVER_CONNECTED and data["server_name"] == "notes":
            connection = integration.server_connections.get(dies) or next(iter(integration._active_connections))
            connection.process.terminate()
            await connection._transport.wait_output_closed()
            await connection._task

    integration.event_bus = SimpleNamespace(emit_with_hooks=emit, get_service=lambda name: None, config={})

    async def run() -> dict:
        try:
            summary = await integration.reload_mcp_servers()
            assert set(integration.server_connections) - set(summary["failed_servers"]) == {"memory", "notes"} - {dies}
            return summary["failed_reasons"]
        finally:
            await integration.shutdown()

    assert asyncio.run(run()) == {dies: "It started, but then it stopped."}
    if dies == "notes":
        assert (EventType.MCP_SERVER_ERROR, "notes") in events
