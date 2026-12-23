import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor.llm.streaming_handler import StreamingHandler
from kollabor.pipe_json import PipeResult, run_json_pipe
from kollabor_events import EventType
from tests.unit.llm import test_queue_processor


@pytest.mark.parametrize(
    "usage,expected",
    [
        ({"prompt_tokens": 12}, (12, None)),
        ({"completion_tokens": 7}, (None, 7)),
        ({"prompt_tokens": 0, "completion_tokens": 7}, (0, 7)),
    ],
)
def test_native_queue_preserves_each_usage_field(usage, expected):
    fixture = test_queue_processor.TestQueueProcessor()
    fixture.setUp()
    try:
        fixture._truncated_turn("done", "stop", usages=[usage, usage])
        payload = next(
            call.args[1] for call in fixture.event_bus.emit_with_hooks.call_args_list
            if call.args[0] == EventType.LLM_REQUEST_POST
        )
        recorder = PipeResult()
        fixture.loop.run_until_complete(recorder.usage(payload, None))
        totals = recorder.totals()
        assert (totals["input_tokens"], totals["output_tokens"]) == tuple(
            None if value is None else value * 2 for value in expected
        )
        if None in expected:
            assert totals["cost_usd"] is None
    finally:
        fixture.tearDown()


@pytest.mark.asyncio
async def test_timeout_keeps_native_streamed_text(capsys):
    class Bus:
        def __init__(self):
            self.services = {}

        async def register_hook(self, hook):
            pass

        def get_service(self, name):
            return self.services.get(name)

        def register_service(self, name, service):
            self.services[name] = service

    class App:
        def __init__(self):
            self.event_bus = Bus()
            self.renderer = MagicMock()
            self.renderer.message_coordinator._display_tap = None
            self.llm_service = SimpleNamespace(
                conversation_manager=SimpleNamespace(current_session_id="s")
            )

        async def start_pipe_mode(self, text, timeout):
            handler = StreamingHandler(MagicMock(), MagicMock(), self.renderer)
            await handler.handle_chunk("partial answer")
            raise SystemExit(124)

    code = await run_json_pipe(App(), "hello", 1)
    result = json.loads(capsys.readouterr().out)
    assert code == 124
    assert result["status"] == "timeout"
    assert result["result"] == "partial answer"


def test_openai_source_retains_missing_usage_field():
    from kollabor_ai.providers.transformers import OpenAIResponseTransformer

    response = OpenAIResponseTransformer.transform_openai_chunk(
        {"choices": [], "usage": {"prompt_tokens": 12}}, "model"
    )
    assert response.usage.prompt_tokens_known is True
    assert response.usage.completion_tokens_known is False
