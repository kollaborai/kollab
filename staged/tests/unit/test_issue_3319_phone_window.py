"""The phone app's native window: dark from the first frame, and no extra bar above the keyboard (#3319, #2159)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAURI = ROOT / "desktop/src-tauri"
PAGE_COLOR = re.search(
    r"body \{[^}]*background: #([0-9a-f]{6});",
    (ROOT / "desktop/mobile/index.html").read_text(encoding="utf-8"),
)[1]
RED, GREEN, BLUE = (int(PAGE_COLOR[start : start + 2], 16) for start in (0, 2, 4))


def phone_window() -> str:
    source = (TAURI / "src/lib.rs").read_text(encoding="utf-8")
    return source[source.index("#[cfg(mobile)]") :]


def test_the_window_has_the_pages_own_color():
    color = re.search(
        r"\.background_color\(\s*tauri::window::Color\((\d+), (\d+), (\d+), 255\)",
        phone_window(),
    )
    assert color and tuple(map(int, color.groups())) == (RED, GREEN, BLUE)


def test_the_launch_screen_has_the_pages_own_color():
    storyboard = (TAURI / "gen/apple/LaunchScreen.storyboard").read_text(
        encoding="utf-8"
    )
    assert "systemBackgroundColor" not in storyboard
    number = r'"([\d.]+)"'
    color = re.search(
        rf'<color key="backgroundColor" red={number} green={number} blue={number} alpha="1"',
        storyboard,
    )
    assert color and tuple(round(float(part) * 255) for part in color.groups()) == (
        RED,
        GREEN,
        BLUE,
    )


def test_an_iphone_shows_no_bar_above_the_keyboard():
    assert re.search(
        r'#\[cfg\(target_os = "ios"\)\]\s*let window = window\.with_input_accessory_view_builder\(\|_\w*\| None\);',
        phone_window(),
    )
