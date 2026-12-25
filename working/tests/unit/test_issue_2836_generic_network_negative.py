"""Generic computer networking questions do not select Kollab skills (#2836)."""

import pytest

from plugins.hub.plugin import HubPlugin


@pytest.mark.parametrize(
    "user_text",
    [
        "How do I connect two computers over a network?",
        "How do I connect my laptop and phone to the office network?",
        "How do I configure a private network interface on Ubuntu?",
        "How do I change my network setup on Ubuntu?",
    ],
)
def test_generic_computer_network_questions_are_not_kollab_help(user_text):
    assert HubPlugin._is_kollabor_harness_help_request(user_text) is False
