"""Regression coverage for slash-command flag extraction."""

import pytest

from kollabor.commands.parser import SlashCommandParser


@pytest.mark.parametrize(
    ("text", "args", "parameters"),
    [
        ("/config --verbose notes", ["--verbose", "notes"], {"verbose": True}),
        ("/config --verbose --quiet notes", ["--verbose", "--quiet", "notes"],
         {"verbose": True, "quiet": True}),
        ("/config -v notes", ["-v", "notes"], {"v": True}),
        ("/config --verbose --verbose", ["--verbose", "--verbose"], {"verbose": True}),
        ('/config --name="café notes" --verbose 文', ["--name=café notes", "--verbose", "文"],
         {"name": "café notes", "verbose": True}),
        ("/config --name=", ["--name="], {"name": ""}),
        ("/config", [], {}),
    ],
)
def test_slash_flags_leave_following_arguments_available(text, args, parameters):
    command = SlashCommandParser().parse_command(text)
    assert command is not None
    assert command.args == args
    assert command.parameters == parameters
