"""At its spend limit an agent makes no model call, keeps what waits, and goes on where it stopped (#2168)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.goals.driver import goal_execution_unavailable_reason
from kollabor.llm.turn_watchdog import TurnWatchdog
from kollabor_agent import queue_processor as queue_module
from kollabor_agent.queue_processor import QueuedInput
from kollabor_agent.spend_limit import SpendLimit
from kollabor_agent.voice_admission import is_voice_origin, issue_voice_admission_context, validate_voice_origin
from kollabor_agent.voice_tool_policy import VOICE_TOOL_POLICY_ID
from kollabor_events.data_models import ConversationMessage
from tests.unit.llm import test_queue_processor as queue_fixtures


class Agent:
    """A real queue whose model costs $1 a call. In its script "tool" calls a tool, anything else ends the turn."""

    def __init__(self, folder, answers):
        self.fixture = queue_fixtures.TestQueueProcessor()
        self.fixture.setUp()
        self.queue = self.fixture.processor
        self.history = self.fixture.conversation_history
        self.answers, self.calls, self.priced = list(answers), [], True
        self.limit = SpendLimit(folder, lambda: "lapis", self.fixture.session_stats, lambda: self.priced)
        self.queue.spend_limit = self.limit
        self.queue._execute_llm_turn_inner = self.call_model
        self.fixture.add_message_fn.side_effect = lambda message, **_: self.history.append(message)

    async def call_model(self, _new_message, parent, execution_context=None):
        self.calls.append([(row.role, row.content) for row in self.history])
        stats = self.fixture.session_stats
        stats["total_cost_usd"] = stats.get("total_cost_usd", 0) + 1
        answer = self.answers.pop(0)
        self.say("assistant", answer)
        self.queue.turn_completed = answer != "tool"
        if answer == "tool":
            self.say("tool", "the tool's result")
        return parent

    def say(self, role, text):
        self.history.append(ConversationMessage(role=role, content=text))

    def run(self, coroutine):
        return self.fixture.loop.run_until_complete(coroutine)

    async def drain(self):
        await self.queue.process_queue(
            None,
            lambda messages: self.queue.process_message_batch(messages, "parent"),
            lambda: self.queue.continue_conversation("parent"),
        )

    async def send(self, text):
        await self.queue.enqueue(text)
        await self.drain()

    async def go_on(self):
        """What the app does when the limit changes."""
        if self.queue.take_up_after_limit():
            await self.drain()

    def rows(self):
        return [(row.role, row.content) for row in self.history]


@pytest.fixture
def agent(tmp_path):
    made = []

    def make(*answers):
        made.append(Agent(tmp_path, answers))
        return made[-1]

    yield make
    for each in made:
        each.fixture.tearDown()


@pytest.fixture
def published(monkeypatch):
    seen = []
    monkeypatch.setattr(
        queue_module, "publish_semantic", lambda _renderer, event, **fields: seen.append((event, fields))
    )
    return seen


@pytest.fixture
def ends(published):
    """The stop reason of every turn that ended."""

    class Ends:
        def __eq__(self, expected):
            return [fields["stop_reason"] for event, fields in published if event == "turn_complete"] == expected

    return Ends()


def test_windows_hear_what_each_call_used(agent, published):
    lapis = agent("tool", "tool", "done")
    lapis.limit.set(2)
    lapis.run(lapis.send("fix it"))
    assert [fields["state"]["used_usd"] for event, fields in published if event == "spend_limit"] == [1, 2, 2]
    assert published[-2][1]["state"]["paused"] and published[-1][0] == "turn_complete"


def test_a_turn_stops_between_two_calls_and_goes_on_there(agent, ends):
    lapis = agent("tool", "tool", "done")
    lapis.limit.set(2)

    lapis.run(lapis.send("fix it"))

    assert len(lapis.calls) == 2, "a third call was made over the limit"
    assert lapis.rows()[-1] == ("tool", "the tool's result"), "every tool call has its result"
    assert ends == ["spend_limit"]
    shown = lapis.fixture.message_display_service
    shown.display_system_message.assert_called_once_with("Paused at the $2 spend limit.")
    shown.display_error_message.assert_not_called()

    lapis.limit.set(5)
    lapis.run(lapis.go_on())

    assert len(lapis.calls) == 3
    assert lapis.rows()[-1] == ("assistant", "done")
    assert [row for row in lapis.rows() if row[0] == "user"] == [("user", "fix it")], "nothing was added to the chat"


def test_new_messages_wait_in_order(agent):
    lapis = agent("done", "first answer", "second answer")
    lapis.limit.set(1)
    lapis.run(lapis.send("one"))
    lapis.run(lapis.send("two"))
    lapis.run(lapis.send("three"))

    assert len(lapis.calls) == 1
    assert lapis.queue.processing_queue.qsize() == 2
    assert not lapis.queue.is_processing

    lapis.limit.set(None)
    lapis.run(lapis.go_on())

    assert lapis.queue.processing_queue.empty()
    told = [text for role, text in lapis.rows() if role == "user"]
    assert "\n".join(told).index("two") < "\n".join(told).index("three")


def test_a_message_that_arrives_as_the_limit_is_reached_waits_too(agent, ends):
    lapis = agent("tool", "answer")
    lapis.limit.set(1)

    async def scenario():
        real = lapis.queue._execute_llm_turn_inner

        async def model(*args, **kwargs):
            result = await real(*args, **kwargs)
            if len(lapis.calls) == 1:
                await lapis.queue.enqueue("and this")
            return result

        lapis.queue._execute_llm_turn_inner = model
        await asyncio.wait_for(lapis.send("fix it"), 5)

    lapis.run(scenario())

    assert len(lapis.calls) == 1
    assert lapis.queue.processing_queue.qsize() == 1
    assert ends == ["spend_limit"], "the open turn has an end"


def test_a_message_of_another_agent_is_read_after_the_limit_is_raised(agent, ends):
    lapis = agent("done", "answer to opal")
    lapis.limit.set(1)
    lapis.run(lapis.send("one"))
    lapis.say("user", "opal: can you help?")  # the hub writes it to the chat, then continues the conversation
    lapis.queue.turn_completed = False
    lapis.run(lapis.queue.continue_conversation("parent"))
    lapis.run(lapis.queue.continue_conversation("parent"))

    assert len(lapis.calls) == 1
    assert ends == ["spend_limit", "spend_limit"]
    lapis.fixture.message_display_service.display_system_message.assert_called_once()

    lapis.limit.set(20)
    lapis.run(lapis.go_on())
    assert lapis.rows()[-1] == ("assistant", "answer to opal")


def test_nothing_starts_by_itself_when_no_work_waits(agent):
    lapis = agent("done")
    lapis.limit.set(1)
    lapis.run(lapis.send("one"))
    lapis.limit.set(5)
    lapis.run(lapis.go_on())
    assert len(lapis.calls) == 1


def test_a_new_chat_does_not_take_up_the_old_turn(agent):
    lapis = agent("tool")
    lapis.limit.set(1)
    lapis.run(lapis.send("fix it"))
    lapis.history[:] = [ConversationMessage(role="system", content="You are Lapis.")]
    lapis.fixture.session_stats.clear()

    assert not lapis.queue.spend_paused, "a new chat starts at $0"
    assert lapis.limit.limit_usd == 1, "and keeps the limit"
    lapis.run(lapis.go_on())
    assert len(lapis.calls) == 1


def test_after_a_restart_the_cut_turn_still_goes_on(agent):
    before = agent("tool")
    before.limit.set(1)
    before.run(before.send("fix it"))

    after = agent("done")
    after.history.extend(before.history)
    after.fixture.session_stats.update(before.fixture.session_stats)  # saved with the chat
    assert after.queue.spend_paused
    after.limit.set(5)
    after.run(after.go_on())
    assert after.rows()[-1] == ("assistant", "done")


def test_a_turn_that_a_person_stopped_stays_stopped(agent):
    lapis = agent()
    lapis.say("tool", "cancelled")
    lapis.fixture.session_stats["total_cost_usd"] = 1
    lapis.limit.set(1)
    lapis.limit.set(5)
    lapis.run(lapis.go_on())
    assert lapis.calls == []


def test_a_model_without_a_price_pauses_only_with_a_limit(agent):
    lapis = agent("one", "two")
    lapis.priced = False
    lapis.run(lapis.send("no limit"))
    assert len(lapis.calls) == 1

    lapis.limit.set(5)
    lapis.run(lapis.send("with a limit"))
    assert len(lapis.calls) == 1
    lapis.say("user", "opal: hello")
    lapis.run(lapis.queue.continue_conversation("parent"))
    lapis.fixture.message_display_service.display_system_message.assert_called_once_with(
        "Paused: no known price for this model."
    )

    lapis.priced = True
    lapis.run(lapis.go_on())
    assert len(lapis.calls) >= 2


def test_a_cut_off_reply_is_not_continued_over_the_limit(tmp_path):
    """One reply can take several calls: a truncated one is asked to go on."""
    fixture = queue_fixtures.TestQueueProcessor()
    fixture.setUp()
    try:
        api = fixture.api_service
        api.provider_type = api.effective_provider_type = "openai"
        api.model = api.effective_model = "gpt-4o"
        api.last_call_identity = ("openai", "gpt-4o")
        api.last_token_usage_is_estimated = False
        api.last_stop_reason = "length"
        api.get_last_token_usage = MagicMock(return_value={"prompt_tokens": 400_000, "completion_tokens": 10_000})
        api.has_pending_tool_calls.return_value = False
        api.get_last_tool_calls.return_value = []
        api.last_thinking_content = None
        fixture.streaming_handler.call_llm = AsyncMock(return_value="a part")
        fixture.response_parser.parse_response.return_value = {
            "content": "a part", "components": {}, "turn_completed": True,
        }
        fixture.response_parser.get_all_tools.return_value = []
        fixture.tool_executor.is_cancelled.return_value = False
        fixture.tool_executor.take_executed_count.return_value = 0
        fixture.conversation_logger.log_assistant_message = AsyncMock(return_value="id")
        fixture.processor._drain_env_block = MagicMock(return_value=None)
        fixture.processor._emit_llm_response_and_handle = AsyncMock(return_value=("a part", False, False))
        limit = SpendLimit(tmp_path, lambda: "lapis", fixture.session_stats, lambda: True)
        limit.set(1)
        fixture.processor.spend_limit = limit

        fixture.loop.run_until_complete(fixture.processor._execute_llm_turn_inner(True, "parent"))

        assert limit.paused
        assert fixture.streaming_handler.call_llm.call_count == 1
    finally:
        fixture.tearDown()


def test_a_timeout_retry_is_not_sent_after_the_limit_is_reached(agent, ends):
    lapis = agent()
    lapis.fixture.session_stats["total_cost_usd"] = 0.5
    lapis.limit.set(5)
    attempts = []

    async def provider(**_kwargs):
        attempts.append(lapis.limit.paused)
        if len(attempts) == 1:
            lapis.fixture.session_stats["total_cost_usd"] = 5
            raise TimeoutError("first request timed out after billing")
        return "retry response"

    lapis.queue._goal_scoped_call_llm = AsyncMock(side_effect=provider)

    async def inner(_new_message, parent, execution_context=None):
        await lapis.queue._call_llm_retry_once_on_timeout()
        return parent

    lapis.queue._execute_llm_turn_inner = inner
    lapis.run(lapis.queue._execute_llm_turn(False, "parent"))

    assert attempts == [False]
    assert ends == ["spend_limit"]
    lapis.fixture.message_display_service.display_system_message.assert_called_once_with(
        "Paused at the $5 spend limit."
    )


def test_the_watchdog_leaves_waiting_messages_alone(agent):
    lapis = agent()
    lapis.fixture.session_stats["total_cost_usd"] = 1
    lapis.limit.set(1)
    lapis.run(lapis.send("one"))
    watchdog = TurnWatchdog(
        queue_processor=lapis.queue, api_service=MagicMock(current_request_task=None),
        message_handler=MagicMock(), restart_queue=MagicMock(), clock=lambda: lapis.queue.last_progress_at,
    )
    assert [watchdog.detect() for _ in range(3)] == [None] * 3
    lapis.limit.set(None)
    assert [watchdog.detect() for _ in range(2)] == [None, "orphaned_queue"]


def test_a_goal_waits_with_the_reason(agent):
    lapis = agent()
    coordinator = MagicMock(_queue_processor=lapis.queue)
    coordinator.profile_manager.get_active_profile.return_value.get_provider.return_value = "openai"
    assert goal_execution_unavailable_reason(coordinator) is None
    lapis.fixture.session_stats["total_cost_usd"] = 5
    lapis.limit.set(5)
    assert goal_execution_unavailable_reason(coordinator) == (
        "Paused at the $5 spend limit. Change the limit or the model, then resume the goal."
    )


def test_without_a_limit_nothing_changes(agent, ends, published):
    lapis = agent("tool", "tool", "done", "done")
    lapis.run(lapis.send("fix it"))
    lapis.queue.spend_limit = None
    lapis.run(lapis.send("and that"))
    assert len(lapis.calls) == 4
    assert ends == []
    assert "spend_limit" not in [event for event, _ in published]


class SpokenTo(Agent):
    """Remembers for each model call whether the voice rules held for its tools, and whether its grant was good."""

    def __init__(self, folder, answers):
        super().__init__(folder, answers)
        self.rules = []

    async def call_model(self, new_message, parent, execution_context=None):
        spoken = is_voice_origin(execution_context)
        self.rules.append(("spoken" if validate_voice_origin(execution_context) else "refused") if spoken else "typed")
        return await super().call_model(new_message, parent, execution_context)

    def speak(self, text):
        binding = dict.fromkeys(
            (
                "owner_id",
                "voice_session_id",
                "control_session_id",
                "conversation_session_id",
                "agent_id",
                "thread_id",
                "voice_provider_profile_id",
                "voice_prompt_revision",
            ),
            "x",
        )
        binding |= {"voice_tool_policy": VOICE_TOOL_POLICY_ID, "generation": 1, "service_lease_epoch": 1}
        self.run(self.send(QueuedInput(text, {}, issue_voice_admission_context(binding, "turn-1"))))


@pytest.fixture
def spoken_to(tmp_path):
    made = []

    def make(*answers):
        made.append(SpokenTo(tmp_path, answers))
        return made[-1]

    yield make
    for each in made:
        each.fixture.tearDown()


def test_a_spoken_turn_goes_on_under_the_voice_rules(spoken_to):
    lapis = spoken_to("tool", "tool", "done", "typed answer")
    lapis.limit.set(1)
    lapis.speak("delete the old logs")
    lapis.limit.set(20)
    lapis.run(lapis.go_on())
    assert lapis.rules == ["spoken", "spoken", "spoken"]

    lapis.run(lapis.send("thanks"))
    assert lapis.rules[3:] == ["typed"], "the voice rules end with the spoken turn"


def test_after_a_restart_the_tools_of_a_cut_spoken_turn_are_refused(spoken_to):
    before = spoken_to("tool")
    before.limit.set(1)
    before.speak("delete the old logs")

    after = spoken_to("tool", "done")
    after.fixture.session_stats.update(before.fixture.session_stats)
    after.run(after.queue.continue_conversation("parent"))  # still at the limit: something else tries to go on
    after.limit.set(20)
    after.run(after.go_on())
    assert after.rules == ["refused", "refused"]


def test_a_new_chat_forgets_that_the_cut_turn_was_spoken(spoken_to):
    lapis = spoken_to("tool", "tool", "done")
    lapis.limit.set(1)
    lapis.speak("delete the old logs")
    lapis.fixture.session_stats.clear()  # New Chat

    lapis.run(lapis.send("fix it"))
    lapis.limit.set(20)
    lapis.run(lapis.go_on())
    assert lapis.rules == ["spoken", "typed", "typed"]


def test_new_words_in_the_pause_do_not_lift_the_voice_rules(spoken_to):
    lapis = spoken_to("tool", "done")
    lapis.limit.set(1)
    lapis.speak("delete the old logs")
    lapis.run(lapis.send("go on"))
    lapis.limit.set(20)
    lapis.run(lapis.go_on())
    assert lapis.rules == ["spoken", "refused"], "typed words join the spoken turn, as they do without a limit"
