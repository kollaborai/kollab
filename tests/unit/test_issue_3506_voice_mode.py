"""Voice mode: what the agent is told about a user who listens, and when (#3506)."""

from __future__ import annotations

import pytest

from kollabor.llm.voice_mode import (
    ANSWER_REMINDER,
    LEASE_S,
    NOT_ON,
    OFF_NOTE,
    REMIND_AFTER_S,
    REMINDER,
    VoiceMode,
    talked_over,
)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def said() -> list[str]:
    return []


@pytest.fixture
def mode(clock, said) -> VoiceMode:
    return VoiceMode(said.append, clock)


def notes(mode: VoiceMode, working_for: float = 0.0) -> list[str]:
    return mode.once_notes(working_for=working_for)


def later(mode: VoiceMode, clock: Clock, seconds: float) -> None:
    """Time goes by in a room that lives: the engine renews voice mode."""
    clock.now += seconds
    mode._until = clock.now + LEASE_S


def test_nothing_is_said_about_voice_until_it_is_on_once(mode):
    assert mode.on is False and mode.state_note() == "" and notes(mode, 999) == []


def test_the_note_says_how_to_talk_and_the_off_note_follows_it(mode):
    mode.turn_on("Talk like a pirate.")
    on = mode.state_note()
    assert on.startswith("Voice mode is on.") and "speak tool" in on
    assert on.endswith("How to talk: Talk like a pirate.")
    assert "<speak>" not in on and "<speak>" in mode.state_note(native_tools=False)
    mode.turn_off()
    assert mode.state_note() == OFF_NOTE


def test_the_note_stays_the_same_text_while_it_is_renewed(mode, clock):
    mode.turn_on("Plainly.")
    first = mode.state_note()
    clock.now += LEASE_S - 1
    mode.turn_on("Plainly.")
    assert mode.state_note() == first  # the same text is not sent to the model again


def test_an_engine_that_dies_ends_voice_mode(mode, clock, said):
    mode.turn_on()
    assert mode.state_note()
    clock.now += LEASE_S
    assert mode.on is False and mode.state_note() == OFF_NOTE
    assert mode.say("Hello?") == NOT_ON and said == []


def test_a_line_goes_to_the_room_only_while_voice_is_on(mode, said):
    assert mode.say("Hi.") == NOT_ON
    mode.turn_on()
    assert mode.say("  Hi there.  ") is None
    assert mode.say("   ") and mode.say(None)  # nothing to say is an error, not silence
    assert said == ["Hi there."]


def test_a_quiet_stretch_gets_one_reminder(mode, clock):
    mode.turn_on()
    later(mode, clock, REMIND_AFTER_S - 1)
    assert notes(mode, 999) == []
    later(mode, clock, 2)
    assert notes(mode, 999) == [REMINDER]
    later(mode, clock, 300)
    assert notes(mode, 999) == []  # once in this stretch
    mode.say("Still on it.")
    later(mode, clock, REMIND_AFTER_S + 5)
    assert notes(mode, 999) == [REMINDER]  # a new one


def test_the_time_it_takes_to_say_a_line_is_not_silence(mode, clock):
    mode.turn_on()
    mode.say("word " * 100)  # about 36 s of talking
    later(mode, clock, 40)
    assert notes(mode, 999) == []


def test_no_reminder_for_an_agent_that_just_started(mode, clock):
    mode.turn_on()
    later(mode, clock, 600)  # voice was on for long, and the agent idle
    assert notes(mode, working_for=3) == []


def test_no_reminder_after_the_agent_said_it_will_be_quiet(mode, clock):
    mode.turn_on()
    mode.say("I'll be quiet until the tests pass.", quiet=True)
    later(mode, clock, 600)
    assert notes(mode, 999) == []
    mode.user_said(spoken=True)  # a new request: the promise was about the last one
    later(mode, clock, REMIND_AFTER_S)
    assert notes(mode, 999) == [REMINDER]


def test_no_reminder_when_voice_is_off(mode, clock):
    mode.turn_on()
    clock.now += LEASE_S  # nobody renewed it
    assert notes(mode, 999) == []


def test_quiet_from_an_xml_tag_is_text(mode, clock):
    mode.turn_on()
    for value, reminded in (("true", False), ("false", True)):
        mode.say("Working.", quiet=value)
        later(mode, clock, 60)
        assert bool(notes(mode, 999)) is reminded


def test_the_next_words_carry_what_the_user_talked_over(mode):
    mode.turn_on()
    mode.user_said(spoken=True, heard="The tests", missed="passed.")
    assert notes(mode) == [talked_over("The tests", "passed.")]
    assert notes(mode) == []  # told once


@pytest.mark.parametrize(
    ("heard", "missed", "told"),
    [
        ("All of it.", "", ""),
        ("", "Hello.", 'The user talked over you. They did not hear "Hello."'),
        ("The", "end.", 'The user talked over you. They heard "The" and not "end."'),
    ],
)
def test_talked_over(heard, missed, told):
    assert talked_over(heard, missed) == told


def test_a_written_answer_to_spoken_words_is_asked_for_once(mode):
    mode.turn_on()
    mode.user_said(spoken=True)
    assert mode.unsaid_answer() == ANSWER_REMINDER
    assert mode.unsaid_answer() is None


@pytest.mark.parametrize("case", ["said", "typed", "off"])
def test_no_answer_is_asked_for(mode, case):
    mode.turn_on()
    mode.user_said(spoken=case != "typed")
    if case == "said":
        mode.say("Four.")
    if case == "off":
        mode.turn_off()
    assert mode.unsaid_answer() is None


def test_turning_voice_off_forgets_what_was_not_told_yet(mode):
    mode.turn_on()
    mode.user_said(spoken=True, missed="Hello.")
    mode.turn_off()
    mode.turn_on()
    assert notes(mode) == [] and mode.unsaid_answer() is None


def test_the_tool_is_ready_for_the_models_api(mode):
    tool = mode.tool()
    assert tool["name"] == "speak"
    schema = tool.get("parameters") or tool.get("input_schema")
    assert set(schema["properties"]) == {"text", "quiet"} and schema["required"] == ["text"]
