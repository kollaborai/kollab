"""The Android back button asks the page first and never ends the app (#3401)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACTIVITY = (
    ROOT
    / "desktop/src-tauri/gen/android/app/src/main/java/ai/kollabor/kollab/MainActivity.kt"
)


def test_back_asks_the_page_and_keeps_the_app_running() -> None:
    source = ACTIVITY.read_text(encoding="utf-8")
    callback = re.search(r"handleOnBackPressed\(\).*?\n    }", source, re.DOTALL)
    assert callback, "the app does not answer the back button"
    # Ending the activity ends the process, which crashes when the app is opened again.
    assert "moveTaskToBack(true)" in callback[0]
    assert "finish" not in callback[0]
    # The page and the first screens answer under the same name.
    assert "window.__KOLLAB_BACK__" in callback[0]
    page = ROOT / "packages/kollabor-webui/frontend/src/phonelink/android-back.ts"
    first_screens = ROOT / "desktop/mobile/app.js"
    for answers in (page, first_screens):
        assert "window.__KOLLAB_BACK__ = " in answers.read_text(encoding="utf-8")
