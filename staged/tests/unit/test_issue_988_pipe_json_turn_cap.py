"""JSON pipe mode preserves usage when its model request cap is reached."""

import json
from types import SimpleNamespace

import pytest

from kollabor.pipe_json import run_json_pipe
from kollabor_events import EventType


class _EventBus:
    def __init__(self):
        self.hooks = {}

    async def register_hook(self, hook):
        self.hooks[hook.event_type] = hook.callback
        return True

    async def emit(self, event_type, data):
        await self.hooks[event_type](data, None)


class _App:
    def __init__(self):
        self.event_bus = _EventBus()
        self.llm_service = SimpleNamespace(
            conversation_manager=SimpleNamespace(
                messages=[], current_session_id="session-988"
            )
        )
        self._pipe_json_error = "stopped at the turn limit (1)"

    async def start_pipe_mode(self, text, timeout):
        await self.event_bus.emit(
            EventType.LLM_REQUEST_POST,
            {
                "provider": "fake",
                "model": "fake-model",
                "usage_source": "provider",
                "reported_input_tokens": 12,
                "reported_output_tokens": 8,
            },
        )
        raise SystemExit(125)


@pytest.mark.asyncio
async def test_pipe_json_turn_cap_reports_status_and_completed_usage(capsys):
    app = _App()

    code = await run_json_pipe(app, "looptool", 30)

    result = json.loads(capsys.readouterr().out)
    assert code == 125
    assert result["status"] == "max_turns"
    assert result["error"] == "stopped at the turn limit (1)"
    assert result["usage"] == {
        "input_tokens": 12,
        "output_tokens": 8,
        "cost_usd": None,
    }
