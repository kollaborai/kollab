"""A spend pause ends an input without treating it as an error or Stop."""

from kollabor_events.chat_stream import outcome_for_stop_reason


def test_spend_limit_is_a_completed_input():
    assert outcome_for_stop_reason("spend_limit") == "completed"
