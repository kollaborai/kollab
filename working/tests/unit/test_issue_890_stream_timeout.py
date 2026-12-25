import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.llm.streaming_handler import StreamingHandler
from kollabor.pipe_json import run_json_pipe
from kollabor_ai.providers.models import StreamingResponse, TextDelta
from tests.unit.test_ghost_response import make_service


@pytest.mark.asyncio
async def test_pipe_timeout_returns_text_from_provider_stream(capsys):
    streamed = asyncio.Event()
    blocked = asyncio.Event()

    class Provider:
        provider_name = "anthropic"

        async def stream(self, messages, tools=None):
            yield StreamingResponse(delta=TextDelta(content="partial answer"))
            # The generator resumes only after the callback has received the chunk.
            streamed.set()
            await blocked.wait()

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
        start_pipe_mode = TerminalLLMChat.start_pipe_mode

        def __init__(self):
            self.event_bus = Bus()
            self.renderer = MagicMock()
            self.renderer.message_coordinator._display_tap = None
            api = make_service()
            api._provider = Provider()
            self.llm_service = SimpleNamespace(
                api_service=api,
                register_hooks=AsyncMock(),
                conversation_manager=SimpleNamespace(current_session_id="session"),
                is_processing=True,
                cancel_processing=False,
            )
            self._start_plugin_supervisor = MagicMock()
            self._load_config_hooks = AsyncMock()
            self._initialize_llm_core = AsyncMock()
            self._initialize_plugins = AsyncMock()
            self.args = SimpleNamespace(json=True)
            self.task = None
            self.llm_service.submit_human_input = self.submit

        async def submit(self, text, source):
            handler = StreamingHandler(self.llm_service.api_service, MagicMock(), self.renderer)
            discovery = asyncio.Event()
            discovery.set()
            self.task = asyncio.create_task(handler.call_llm(
                [{"role": "user", "content": text}], [], discovery, lambda: False
            ))
            ready = asyncio.create_task(streamed.wait())
            try:
                done, _ = await asyncio.wait(
                    (ready, self.task), return_when=asyncio.FIRST_COMPLETED
                )
                if self.task in done:
                    await self.task
                    raise AssertionError("provider finished before streaming")
            finally:
                ready.cancel()
                await asyncio.gather(ready, return_exceptions=True)
            return {"status": "submitted"}

        async def _cleanup_or_raise(self):
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    code = await run_json_pipe(App(), "hello", 0)
    result = json.loads(capsys.readouterr().out)
    assert code == 124
    assert result["status"] == "timeout"
    assert result["result"] == "partial answer"
