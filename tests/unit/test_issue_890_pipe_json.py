import json
from types import SimpleNamespace

import pytest

from kollabor.pipe_json import run_json_pipe
from kollabor_events import EventType


class Bus:
    def __init__(self):
        self.hooks = {}

    async def register_hook(self, hook):
        self.hooks[hook.event_type] = hook.callback
        return True

    async def emit(self, event_type, data):
        await self.hooks[event_type](data, None)


class App:
    def __init__(self, outcome):
        self.event_bus = Bus()
        self.outcome = outcome
        self.llm_service = SimpleNamespace(
            conversation_manager=SimpleNamespace(current_session_id="session-123")
        )

    async def start_pipe_mode(self, text, timeout):
        print("startup noise")
        await self.event_bus.emit(EventType.TOOL_CALL_POST, {
            "tool_data": {"type": "terminal"},
            "result": {"tool_type": "terminal", "success": True},
        })
        if self.outcome == "error":
            await self.event_bus.emit(EventType.LLM_REQUEST_ERROR, {"message": "provider failed"})
        if self.outcome == "timeout":
            raise SystemExit(124)
        await self.event_bus.emit(EventType.LLM_RESPONSE_POST, {"clean_response": "ok"})
        print("ok")


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome,code", [("finished", 0), ("timeout", 124), ("error", 1)])
async def test_pipe_json_status_and_output(outcome, code, capsys):
    result_code = await run_json_pipe(App(outcome), "hello", 1)
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result_code == code
    assert result["status"] == outcome
    assert result["error"] == ("provider failed" if outcome == "error" else
                                "Timeout reached after 1s" if outcome == "timeout" else None)
    assert result["tool_calls"] == [{"name": "terminal", "success": True}]
    assert result["usage"] == {"input_tokens": None, "output_tokens": None, "cost_usd": None}
    assert result["session"] == "session-123"
    assert result["result"] == ("" if outcome == "timeout" else "ok")
