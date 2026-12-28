import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "screen_guard", Path(__file__).with_name("test_issue_2349_no_loadout_on_screen.py")
)
screen_guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screen_guard)


def test_standalone_lowercase_visible_label_is_detected() -> None:
    assert screen_guard._is_user_visible_text("loadout")
