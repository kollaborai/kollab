"""Words that need no model: a spoken stop, and a goodbye (#3506)."""

import pytest
from kollabor_voice.responder import is_goodbye, is_stop


@pytest.mark.parametrize(
    "line",
    ["Stop.", "stop", "Okay, stop.", "No, no, stop!", "Please stop that.", "Cancel it.", "abort", "Stop, stop, stop."],
)
def test_a_stop_is_the_whole_line(line):
    assert is_stop(line) and not is_goodbye(line)


@pytest.mark.parametrize(
    "line",
    [
        "Stop the server.", "Don't stop.", "Can you stop?", "stop and tell me what you did",
        "The bus stop.", "nonstop", "Cancel my 3 o'clock meeting.", "", ".",
    ],
)
def test_a_stop_inside_a_request_is_a_request(line):
    assert not is_stop(line)


@pytest.mark.parametrize(
    "line",
    [
        "Goodbye.", "Good bye!", "Bye.", "bye-bye", "Okay, that's all, thanks.", "That is all for now.",
        "Stop listening.", "Good night.", "Thanks, bye.", "See you later.", "Go to sleep now.",
    ],
)
def test_a_goodbye_is_the_whole_line(line):
    assert is_goodbye(line) and not is_stop(line)


@pytest.mark.parametrize(
    "line",
    [
        "Say goodbye to her for me.", "That's all I know about it.", "Is that all?", "Buy milk.",
        "Stop listening to that port.", "Good night mode should be on.", "",
    ],
)
def test_a_goodbye_inside_a_request_is_a_request(line):
    assert not is_goodbye(line)
