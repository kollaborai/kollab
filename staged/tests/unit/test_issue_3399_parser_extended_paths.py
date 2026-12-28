"""Issue #3399: a Windows extended-length path after a slash command stays one argument with its separators."""

import pytest

from kollabor.commands.parser import SlashCommandParser


def _args(line):
    command = SlashCommandParser().parse_command(line)
    assert command is not None
    assert command.name == "open"
    return command.args


# The trailing-separator case is followed by another argument: at the end of the line it would reach the same
# result through shlex's fallback, so only this form proves the rewrite keeps the separator.
@pytest.mark.parametrize(
    ("line", "expected_args"),
    [
        (r"/open \\?\C:\folder\file.txt", [r"\\?\C:\folder\file.txt"]),
        (r"/open \\?\UNC\server\share\file.txt", [r"\\?\UNC\server\share\file.txt"]),
        (r"/open --path=\\?\C:\folder\file.txt", [r"--path=\\?\C:\folder\file.txt"]),
        (r"/open \\?\C:\folder\ --mode=read", ["\\\\?\\C:\\folder\\", "--mode=read"]),
        # Backslashes and apostrophes are part of such a path. Double quotes hold its spaces together, as in a shell.
        (r"/open \\?\C:\_cache\file.txt", [r"\\?\C:\_cache\file.txt"]),
        (r"/open --path=\\?\C:\.config\file", [r"--path=\\?\C:\.config\file"]),
        (r"/open \\?\C:\#notes\file", [r"\\?\C:\#notes\file"]),
        (r"/open \\?\C:\O'Brien's\file next", [r"\\?\C:\O'Brien's\file", "next"]),
        (r'/open \\?\C:\folder" spaced name"\file next', [r"\\?\C:\folder spaced name\file", "next"]),
        (r'/open \\?\C:\folder\"spaced name" next', [r"\\?\C:\folder\spaced name", "next"]),
    ],
)
def test_extended_length_path_is_one_intact_argument(line, expected_args):
    assert _args(line) == expected_args


# A path with a space has to be quoted, and in double quotes shlex turns two backslashes into one.
@pytest.mark.parametrize(
    ("line", "expected_args"),
    [
        (r'/open "\\?\C:\my folder\file.txt"', [r"\\?\C:\my folder\file.txt"]),
        (
            r'/open "\\server\my share\file.txt" --mode=read',
            [r"\\server\my share\file.txt", "--mode=read"],
        ),
        (
            r'/open --path="\\?\C:\my folder\file.txt"',
            [r"--path=\\?\C:\my folder\file.txt"],
        ),
        (r'/open "C:\my folder\" --mode=read', ["C:\\my folder\\", "--mode=read"]),
    ],
)
def test_double_quoted_windows_path_is_kept_as_typed(line, expected_args):
    assert _args(line) == expected_args


@pytest.mark.parametrize(
    ("line", "expected_args"),
    [
        (r'/open "\\\\server\\my share\\file.txt"', [r"\\server\my share\file.txt"]),
        (r'/open "C:\\my folder\\file.txt"', [r"C:\my folder\file.txt"]),
        (r'/open "say \"hello\" twice"', ['say "hello" twice']),
        (r'/open "\\ \"quoted\" word"', ['\\ "quoted" word']),
        (r'/open "C:\docs\" hello"', ['C:\\docs" hello']),
    ],
)
def test_escapes_typed_on_purpose_still_count(line, expected_args):
    assert _args(line) == expected_args


@pytest.mark.parametrize("path", [r"C:\folder\my", r"\\server\share\my", r"\\?\C:\folder\my"])
def test_a_space_after_a_separator_ends_every_windows_path(path):
    # So `C:\folder\ --mode=read` is two arguments. A path with a space is quoted.
    assert _args(f"/open {path}\\ file.txt") == [f"{path}\\", "file.txt"]
    assert _args(f'/open "{path}\\ file.txt"') == [f"{path}\\ file.txt"]
