"""A JSON pipe run that ends in error exits with code 1 (#890).

docs/specs/pipe-json-result.md: finished exits 0, timeout 124, error 1.
"""

import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import kollabor.cli as cli
from kollabor.application import TerminalLLMChat
from kollabor.pipe_json import run_json_pipe
from kollabor_events import EventBus

USAGE = {"input_tokens": None, "output_tokens": None, "cost_usd": None}


def _json_line(status, error=None):
    return json.dumps(
        {
            "result": "ok" if status == "finished" else "",
            "status": status,
            "error": error,
            "tool_calls": [],
            "usage": USAGE,
            "session": "s",
        }
    )


@pytest.mark.asyncio
async def test_unknown_slash_command_json_run_exits_with_code_one(capsys):
    # `/unknown` reaches the pipe slash parser, which exits with code 2.
    app = object.__new__(TerminalLLMChat)
    app.start_pipe_mode = TerminalLLMChat.start_pipe_mode.__get__(app)
    app.renderer = SimpleNamespace(
        pipe_mode=False, message_renderer=SimpleNamespace(pipe_mode=False)
    )
    app.args = SimpleNamespace(json=True)
    app.event_bus = EventBus()
    app.llm_service = SimpleNamespace(
        api_service=SimpleNamespace(is_provider_available=lambda: True),
        register_hooks=AsyncMock(),
        conversation_manager=SimpleNamespace(current_session_id="s"),
    )
    app._start_plugin_supervisor = MagicMock()
    app._load_config_hooks = AsyncMock()
    app._initialize_llm_core = AsyncMock()
    app._initialize_plugins = AsyncMock()
    app._cleanup_or_raise = AsyncMock()
    app.input_handler = SimpleNamespace(
        slash_parser=SimpleNamespace(parse_command=lambda text: None),
    )

    async def cleanup_then_exit(code):
        raise SystemExit(code)

    app._cleanup_then_exit = cleanup_then_exit

    code = await run_json_pipe(app, "/unknown", 1)
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert code == 1


def _run_cli_json(monkeypatch, fake_cli_main):
    monkeypatch.setattr(sys, "argv", ["kollab", "-p", "--json", "hello"])
    monkeypatch.setattr(cli, "_cli_main", fake_cli_main)
    with pytest.raises(SystemExit) as exc_info:
        cli.cli_main()
    return exc_info.value.code


def test_cli_json_usage_error_exits_with_code_one(monkeypatch, capsys):
    # argparse exits 2 before any run starts, so no JSON line is printed.
    def usage_error():
        print("usage: kollab -p --json [options] [text]", file=sys.stderr)
        raise SystemExit(2)

    code = _run_cli_json(monkeypatch, usage_error)
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert code == 1


def test_cli_json_error_after_finished_line_exits_with_code_one(monkeypatch, capsys):
    def finished_then_exit():
        print(_json_line("finished"))
        raise SystemExit(3)

    code = _run_cli_json(monkeypatch, finished_then_exit)
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert code == 1


def test_cli_json_timeout_keeps_code_124(monkeypatch, capsys):
    def timed_out():
        print(_json_line("timeout", "Timeout reached after 1s"))
        raise SystemExit(124)

    code = _run_cli_json(monkeypatch, timed_out)
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "timeout"
    assert code == 124
