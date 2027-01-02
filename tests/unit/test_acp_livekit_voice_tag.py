"""An agent CLI (ACP) in voice mode: spoken words are the user's words, like typed ones.

#1079 gave a room's spoken turn a voice preamble of its own and queued it behind the
running turn. Since #3506 the agent itself listens: spoken words steer the running turn,
and one note in front of the user's next words says that voice mode is on or off.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from kollabor_voice.responder import STOP_LINE

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.llm.llm_coordinator import LLMService
from kollabor.llm.voice_mode import ANSWER_REMINDER, OFF_NOTE, ON_NOTE, VoiceMode
from kollabor_agent.voice_admission import issue_voice_admission_context

BINDING = {
    "owner_id": "room-owner",
    "voice_session_id": "vs-1",
    "control_session_id": "cs-1",
    "conversation_session_id": "conv-1",
    "agent_id": "agent-1",
    "thread_id": None,
    "voice_provider_profile_id": "pp-1",
    "voice_prompt_revision": "rev-1",
    "voice_tool_policy": "standard",
    "generation": 3,
    "service_lease_epoch": 7,
}


class FakeExtension:
    """Records every `session/steering` call."""

    def __init__(self):
        self.received = []

    async def ext_method(self, method, params):
        assert method == "session/steering"
        self.received.append(params["prompt"][0]["text"])
        return {}


class Room:
    """A chat on an agent CLI: `busy` has a turn running, so words steer it."""

    def __init__(self, *, busy=True):
        self.extension = FakeExtension()
        self.runner = ACPRunner(ACPProfile("test", ("test",)))
        self.runner.session_id = "session"
        self.runner.initialize_metadata = {"steering": {"supported": True}}
        self.runner._connection = self.extension
        if busy:
            self.runner._active_turn_id = 1
            self.runner._active_generation = 1
            # A real running turn carries its admission's request id and turn id (#1371).
            self.runner._active_context = SimpleNamespace(
                thread_id=None, origin={}, request_id="active-req", turn_id=1
            )
        orchestrator = object.__new__(ACPOrchestrator)
        orchestrator._runner = self.runner
        self.recorded = []
        orchestrator._record_user = lambda *args, **kwargs: self.recorded.append(args[1])
        orchestrator._parents = {}
        self.acp = SimpleNamespace(
            runner=self.runner,
            steer=orchestrator.steer,
            admit=self._admit,
            supports_image_input=False,
            voice_rules_epochs=set(),
            voice_turns={},
        )
        self.queued = []
        self.refuse = None
        self.acp.active = True
        self.said, self.stops = [], []
        self.service = object.__new__(LLMService)
        self.service.voice_mode = VoiceMode(self.said.append)
        self.service.event_bus = SimpleNamespace(
            get_service=lambda name: self.acp if name == "acp_orchestrator" else None
        )
        self.service._queue_processor = SimpleNamespace(is_processing=busy)
        self.service.tool_executor = SimpleNamespace(yes_approvals=MagicMock(has_open_ask=lambda: False))
        self.service.conversation_manager = SimpleNamespace(current_session_id="chat")
        self.service.cancel_current_request = lambda: self.stops.append("stop")

    def _admit(self, text, *, prompt_context=None, record=True, **_kwargs):
        if self.refuse:
            raise ACPError(self.refuse)
        self.queued.append((prompt_context, text, record))
        return SimpleNamespace(request_id="req", generation=1, turn_id=len(self.queued))

    async def say(self, text, **origin):
        """Words from the room's microphone; from the keyboard with `typed=True`. They come
        in the way every message does, through the USER_INPUT hook."""
        data = {"message": text, "request_id": "req-1"}
        if not origin.pop("typed", False):
            data["origin_context"] = {
                **issue_voice_admission_context(BINDING, f"turn-{text}"), **origin
            }
        return await self.service._handle_user_input(data, SimpleNamespace(source="state_rpc"))


@pytest.mark.asyncio
async def test_spoken_words_steer_the_running_turn_and_the_first_say_that_voice_is_on():
    room = Room()
    room.service.voice_mode.turn_on("Be brief.")

    assert (await room.say("is it green"))["status"] == "injected"
    assert (await room.say("and the tests"))["status"] == "injected"

    first, second = room.extension.received
    assert first == f"{ON_NOTE}\nHow to talk: Be brief.\n\n---\n\nis it green"
    assert second == "and the tests"
    assert room.recorded == ["is it green", "and the tests"]  # the chat shows only the words
    assert room.queued == []


@pytest.mark.asyncio
async def test_an_idle_agent_gets_the_note_with_its_next_turn():
    room = Room(busy=False)
    room.service.voice_mode.turn_on()

    assert (await room.say("is it green"))["status"] == "queued"
    assert (await room.say("and now", typed=True))["status"] == "queued"

    assert room.queued == [(ON_NOTE, "is it green", True), (None, "and now", True)]
    assert room.acp.voice_turns == {}  # the room plays its own sound, not this device


@pytest.mark.asyncio
async def test_a_new_session_of_the_agent_cli_is_told_again():
    room = Room(busy=False)
    room.service.voice_mode.turn_on()
    await room.say("one")
    room.runner.session_id = "another"  # it restarted, or the chat was cleared
    await room.say("two")
    await room.say("three")

    assert [note for note, _, _ in room.queued] == [ON_NOTE, ON_NOTE, None]


@pytest.mark.asyncio
async def test_a_refused_message_leaves_the_note_to_the_next_one():
    room = Room(busy=False)
    room.service.voice_mode.turn_on()
    room.refuse = "ACP prompt queue is full"
    assert (await room.say("is it green"))["status"] == "rejected"
    room.refuse = None
    await room.say("is it green")

    assert room.queued == [(ON_NOTE, "is it green", True)]


@pytest.mark.asyncio
async def test_when_voice_ends_the_next_words_say_so_once():
    room = Room(busy=False)
    voice_mode = room.service.voice_mode
    voice_mode.turn_on()
    await room.say("is it green")
    voice_mode.turn_off()
    await room.say("thanks", typed=True)
    await room.say("next", typed=True)

    assert [note for note, _, _ in room.queued] == [ON_NOTE, OFF_NOTE, None]


@pytest.mark.asyncio
async def test_what_the_user_talked_over_goes_along_once():
    room = Room()
    room.service.voice_mode.turn_on()
    await room.say("is it green")
    await room.say("never mind", voice_heard="The build", voice_missed="is green.")
    await room.say("go on")

    note = 'The user talked over you. They heard "The build" and not "is green."'
    assert room.extension.received[1:] == [f"{note}\n\n---\n\nnever mind", "go on"]


@pytest.mark.asyncio
async def test_the_agent_owes_an_answer_out_loud_to_spoken_words_only():
    room = Room()
    voice_mode = room.service.voice_mode
    voice_mode.turn_on()
    await room.say("is it green")
    assert voice_mode.unsaid_answer() == ANSWER_REMINDER
    await room.say("is it green", typed=True)
    assert voice_mode.unsaid_answer() is None


@pytest.mark.asyncio
async def test_a_spoken_stop_ends_the_turn_and_never_reaches_the_agent():
    room = Room()
    room.service.voice_mode.turn_on()
    assert await room.say("Stop.") == {"status": "submitted"}
    assert room.stops == ["stop"] and room.said == [STOP_LINE]

    await room.say("Stop.", typed=True)  # typed, it is a message like any other
    assert room.stops == ["stop"] and room.recorded == ["Stop."]


@pytest.mark.asyncio
async def test_words_with_an_expired_grant_are_refused():
    room = Room()
    room.service.voice_mode.turn_on()
    said = await room.say("deploy it", admission_capability="expired")
    assert said["status"] == "rejected"
    assert room.extension.received == room.queued == room.recorded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("busy", [False, True])
async def test_the_rooms_greeting_is_never_written_down_as_the_users_words(busy):
    """Also when the agent starts to work right before it: then it waits its turn."""
    room = Room(busy=busy)
    room.service.voice_mode.turn_on()

    assert (await room.say("Say hi.", voice_hidden=True))["status"] == "queued"

    assert room.queued == [(ON_NOTE, "Say hi.", False)]
    assert room.extension.received == room.recorded == []


@pytest.mark.asyncio
async def test_without_voice_mode_nothing_is_added():
    """Also for a marker nobody issued: only the room's own grant turns voice mode on."""
    room = Room()
    data = {
        "message": "please also run the tests",
        "request_id": "req-1",
        "origin_context": {"source": "livekit_voice", "voice_session_id": "forged"},
    }
    result = await room.service._admit_acp(room.acp, data, "state_rpc")
    await room.say("and deploy", typed=True)

    assert result["status"] == "injected"
    assert room.extension.received == ["please also run the tests", "and deploy"]
    assert not room.acp.voice_rules_epochs
