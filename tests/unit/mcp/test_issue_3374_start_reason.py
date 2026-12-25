"""An MCP server that does not start says why, in words for a person (#3374)."""

import asyncio
import os
import subprocess
import sys

import pytest

from kollabor_agent.mcp_integration import MCPIntegration, MCPRequestTimeoutError, MCPServerConnection

SECRET = "sk-only-for-the-server"


def _python(tmp_path, source: str) -> str:
    server = tmp_path / "server.py"
    server.write_text(source, encoding="utf-8")
    return subprocess.list2cmdline([sys.executable, "-u", str(server)])


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Connect one server as the web UI does, and return the reason that comes back."""
    monkeypatch.setenv("HOME", str(tmp_path))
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
        ("npx-missing-here/npx -y server-memory", "Node.js is not installed on this computer."),
        ("docker-missing-here/docker run server", "Docker is not installed on this computer."),
        ("nowhere/my-server --stdio", "The program my-server is not installed on this computer."),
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


@pytest.mark.parametrize("settings", [{}, {"args": ["one"]}])
@pytest.mark.parametrize("command", ["my-server '--name", "my-server --name\\"])
def test_a_command_that_is_cut_off_says_so(start, command, settings):
    assert start(command, settings) == "Its command is cut off: a quote is not closed, or it ends with a backslash."


@pytest.mark.skipif(os.name == "nt", reason="Windows does not read a script's first line")
@pytest.mark.parametrize("command", ["{0}/my-server", "./my-server", "my-server"])
def test_a_script_that_is_there_is_not_called_missing(start, tmp_path, command):
    script = tmp_path / "my-server"
    script.write_text("#!/nowhere/node\n", encoding="utf-8")
    script.chmod(0o755)
    reason = start(command.format(tmp_path), {"env": {"PATH": str(tmp_path)}})
    assert reason == "A program it needs is not installed on this computer."


def test_a_missing_folder_is_not_taken_for_a_missing_program(start, tmp_path):
    reason = start(subprocess.list2cmdline([sys.executable]), workspace=tmp_path / "gone")
    assert reason == "The folder it starts in is missing or cannot be opened."


def test_a_script_whose_program_is_missing_says_so(start, tmp_path):
    # `npx` can be there while the Node.js it runs on is gone: the shell's answer is 127.
    reason = start(_python(tmp_path, "raise SystemExit(127)\n"))
    assert reason == "A program it needs is not installed on this computer."


def test_a_server_that_stops_names_the_exit_code_and_no_output(start, tmp_path):
    reason = start(_python(tmp_path, "import os, sys\nsys.exit('Traceback: bad token ' + os.environ['TOKEN'])\n"))
    assert reason == "It stopped while it was starting (exit code 1)."


def test_a_server_that_refuses_keeps_its_message_out(start, tmp_path):
    reason = start(_python(tmp_path, (
        "import json, os, sys\n"
        "request = json.loads(sys.stdin.readline())\n"
        "error = {'code': 1, 'message': 'bad token ' + os.environ['TOKEN']}\n"
        "print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'error': error}), flush=True)\n"
        "sys.stdin.read()\n"
    )))
    assert reason == "It answered the start with an error."


def test_a_silent_server_names_the_wait(start, tmp_path, monkeypatch):
    async def no_answer(connection, request, timeout):
        assert timeout == connection.startup_timeout
        raise MCPRequestTimeoutError(request["method"])

    monkeypatch.setattr(MCPServerConnection, "_send_request", no_answer)
    assert start(_python(tmp_path, "import sys\nsys.stdin.read()\n")) == "It did not answer within 15 seconds."


@pytest.mark.parametrize(
    "settings",
    [{"command": ""}, {"command": None}, {"command": "server", "args": "--stdio"}, {"type": "http"}, {"type": None}],
)
def test_settings_without_a_program_to_start_say_so(start, settings):
    assert start("server", settings) == "Its settings do not name a program that Kollab can start."


def test_a_server_that_starts_has_no_reason(start, tmp_path):
    assert start(_python(tmp_path, (
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if 'id' in request:\n"
        "        tools = [{'name': 'remember', 'inputSchema': {'type': 'object'}}]\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {'tools': tools}}), flush=True)\n"
    ))) == ""
