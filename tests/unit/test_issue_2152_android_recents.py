"""The Android app switcher shows no app content, as the iOS cover does (#2152)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACTIVITY = ROOT / "desktop/src-tauri/gen/android/app/src/main/java/ai/kollabor/kollab/MainActivity.kt"


def _method(name: str) -> str:
    source = ACTIVITY.read_text(encoding="utf-8")
    match = re.search(rf"override fun {name}\([^)]*\) \{{(.*?)\n  \}}", source, re.S)
    assert match, f"MainActivity has no {name}"
    return match.group(1)


def test_android_13_and_later_turn_off_the_recents_screenshot():
    body = _method("onCreate")
    assert "Build.VERSION_CODES.TIRAMISU" in body
    assert "setRecentsScreenshotEnabled(false)" in body


def test_older_android_blanks_the_snapshot_only_while_paused():
    pause, resume = _method("onPause"), _method("onResume")
    assert "window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)" in pause
    assert "window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)" in resume
    assert "< Build.VERSION_CODES.TIRAMISU" in pause and "< Build.VERSION_CODES.TIRAMISU" in resume
