"""Unrelated character work must not select the Kollab mascot skill (#2836)."""

from plugins.hub.plugin import HubPlugin


def test_fantasy_novel_character_creation_is_not_mascot_help():
    request = "Help me create a character for my fantasy novel"

    assert HubPlugin._is_kollabor_mascot_creation_request(request) is False


def test_agent_character_creation_still_selects_mascot_help():
    request = "Help me create a character for my agent"

    assert HubPlugin._is_kollabor_mascot_creation_request(request) is True
