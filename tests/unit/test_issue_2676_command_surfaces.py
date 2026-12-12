"""#2676: every command the web palette offers says where it works; none is terminal-only."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from test_issue_2671_web_slash_screens import _palette  # noqa: E402

from kollabor.panels import PANEL_LOCATIONS, command_surface  # noqa: E402


def test_every_web_command_has_a_surface_and_none_is_terminal_only():
    palette = _palette()
    assert palette, "the palette is empty"
    for entry in palette:
        assert entry.get("surfaces") in ("web", "both"), f"/{entry['name']} has no web surface"


def test_a_command_that_opens_a_screen_names_it():
    by_name = {entry["name"]: entry for entry in _palette()}
    for name in ("providers", "profiles", "add-provider", "agent", "updates", "config"):
        entry = by_name[name]
        assert entry["surfaces"] == "web", name
        label = entry["screen"]
        assert label and "→" not in label, f"/{name}: {label!r}"
        assert label.replace(" › ", " → ") .startswith(PANEL_LOCATIONS[entry["panel"]].split(" (")[0])
    assert by_name["providers"]["screen"] == "Settings › Providers"


def test_a_command_that_runs_in_chat_has_no_screen():
    by_name = {entry["name"]: entry for entry in _palette()}
    for name in ("help", "permissions", "skills", "new"):
        assert by_name[name]["surfaces"] == "both", name
        assert not by_name[name].get("screen"), name


@pytest.mark.parametrize(
    ("mode", "panel", "expected"),
    [("altview", None, "terminal"), ("altview", "agents", "web"), ("instant", None, "both")],
)
def test_command_surface_rule(mode, panel, expected):
    assert command_surface(mode, panel) == expected
