"""Regression coverage for dot components in slash-command paths."""

import pytest

from kollabor.commands.parser import SlashCommandParser


@pytest.mark.parametrize(
    "path",
    [
        r"folder\..\secret.txt",
        r"folder\.\secret.txt",
        r".\folder\..\secret.txt",
        r"folder\..",
        r"folder\.",
        r"C:\folder\..\secret.txt",
        r"\folder\..\secret.txt",
        r"\\server\share\..\secret.txt",
        r"資料\..\秘密.txt",
    ],
)
def test_dot_components_keep_separators(path):
    command = SlashCommandParser().parse_command(f"/open {path}")
    assert command.args == [path]


def test_dot_path_before_another_argument():
    command = SlashCommandParser().parse_command(r"/open folder\..\file.txt --mode=read")
    assert command.args == [r"folder\..\file.txt", "--mode=read"]


def test_dot_prefix_that_is_not_a_component_remains_a_shell_escape():
    command = SlashCommandParser().parse_command(r"/open file\.name.txt")
    assert command.args == ["file.name.txt"]
