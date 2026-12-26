"""The agent said its answer out loud and has nothing left to write (#3506).

It is asked for a single period then. Some models send nothing at all instead, and that
ends the turn just the same: the chat shows no "empty reply" for it, and a custom endpoint
is not asked again for minutes until the user hears about a problem.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutionResult
from kollabor_ai.providers.errors import EmptyResponseError
from tests.unit.test_ghost_response import make_service
from tests.unit.test_issue_3506_agent_speaks import Agent


class ToolAgent(Agent):
    """A reply that is a list is a round that calls those tools."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(loop)
        self.options: list[dict] = []  # what each model call was given
        self.pending: list[SimpleNamespace] = []
        self.meanwhile = AsyncMock()  # runs while the tools do
        self.tools.tool_calling_enabled = True
        self.tools.execute_tool_calls = AsyncMock(side_effect=self._run_tools)
        api = self._case.api_service
        api.has_pending_tool_calls = lambda: bool(self.pending)
        api.get_last_tool_calls = lambda: self.pending
        api.format_tool_result = lambda _id, text, is_error: {"role": "tool", "content": text}
        api.get_last_provider_reasoning.return_value = None

    async def _answer(self, *args, **kwargs) -> str:
        self.options.append(kwargs)
        names = self.replies[0] if isinstance(self.replies[0], list) else []
        self.pending = [SimpleNamespace(id=f"call-{n}", name=name, input={}) for n, name in enumerate(names)]
        if names:
            self.replies[0] = ""
        return await super()._answer(*args, **kwargs)

    async def _run_tools(self, *_args, **_kwargs) -> list[ToolExecutionResult]:
        await self.meanwhile()
        done = []
        for call in self.pending:
            name, _, how = call.name.partition(" ")
            error = self.voice.say("All green.", quiet=how == "quietly") if name == "speak" else None
            done.append(ToolExecutionResult(call.id, name, error is None, output="ok", error=error or ""))
        return done


@pytest.fixture
def agent():
    loop = asyncio.new_event_loop()
    yield ToolAgent(loop)
    loop.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("nothing", ["", "\n"])
async def test_nothing_after_the_last_line_is_a_quiet_reply(agent, nothing):
    agent.voice.turn_on()
    agent.replies = [["terminal"], ["terminal", "speak"], nothing]
    await agent.hear("is it green")
    await agent.run()

    assert agent.said == ["All green."] and agent.calls == 3
    assert [options.get("may_be_empty", False) for options in agent.options] == [False, False, True]
    reply = agent.history[-1]
    assert reply.content == "." and reply.metadata["voice_turn_id"]  # what the chat shows nothing for


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "round_before",
    [
        ["terminal"],  # it said nothing
        ["speak", "terminal"],  # and what came out of the tool?
        ["speak quietly"],  # "I'll be quiet until I'm done": then it is not done
    ],
)
async def test_an_agent_that_is_not_done_talking_sent_an_empty_reply(agent, round_before):
    agent.voice.turn_on()
    agent.replies = [round_before, ""]
    await agent.hear("is it green")
    await agent.run()

    assert not any(options.get("may_be_empty") for options in agent.options)
    assert agent.history[-1].content == ""


@pytest.mark.asyncio
async def test_words_said_meanwhile_are_owed_an_answer(agent):
    agent.voice.turn_on()
    agent.meanwhile = lambda: agent.hear("and the tests?", "turn-2")
    agent.replies = [["speak"], ""]
    await agent.hear("is it green")
    await agent.run()

    assert not any(options.get("may_be_empty") for options in agent.options)


class SilentEndpoint:
    """A custom endpoint whose model writes nothing."""

    provider_name = "custom"

    def __init__(self, code: str) -> None:
        self.code, self.calls = code, 0

    async def stream(self, messages, tools=None):
        self.calls += 1
        raise EmptyResponseError("Custom API returned an empty streaming response", "custom", error_code=self.code)
        yield


def service_after_a_tool_call(code: str):
    service = make_service()
    service._provider = SilentEndpoint(code)
    service.last_tool_calls = [SimpleNamespace(id="call-1", name="speak", input={})]
    service.last_token_usage = {"prompt_tokens": 900, "completion_tokens": 9, "total_tokens": 909}
    service.last_stop_reason = "tool_calls"
    return service


@pytest.mark.asyncio
async def test_an_empty_answer_that_may_be_empty_is_taken_the_first_time():
    service = service_after_a_tool_call("empty_response")

    answer = await service.call_llm([{"role": "user", "content": "is it green"}], tools=[], may_be_empty=True)

    assert answer == "" and service._provider.calls == 1
    # Nothing of the answer before it: that one's tool would run a second time.
    assert not service.has_pending_tool_calls()
    assert not service.get_last_token_usage() and service.last_stop_reason == "stop"


@pytest.mark.asyncio
async def test_a_conversation_that_got_too_long_is_still_an_error():
    service = service_after_a_tool_call("context_window_exceeded")

    with pytest.raises(EmptyResponseError):
        await service.call_llm([{"role": "user", "content": "is it green"}], tools=[], may_be_empty=True)
