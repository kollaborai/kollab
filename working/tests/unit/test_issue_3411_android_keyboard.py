"""On older web views the Android app itself keeps the page above the keyboard (#3411)."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "desktop/src-tauri/gen/android/app/src/main"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def test_the_page_is_padded_by_the_keyboard_on_old_web_views() -> None:
    source = (APP / "java/ai/kollabor/kollab/MainActivity.kt").read_text(
        encoding="utf-8"
    )
    listener = re.search(
        r"setOnApplyWindowInsetsListener\(.*?CONSUMED", source, re.DOTALL
    )
    assert listener, "nothing makes room for the keyboard"
    for part in ("ime()", "systemBars()", "displayCutout()", "setPadding("):
        assert part in listener[0]
    # From 139 on the web view makes the room itself; doing it twice would leave a gap.
    assert re.search(r">= 139\) return", source)


def test_android_before_11_reports_the_keyboard() -> None:
    manifest = ET.parse(APP / "AndroidManifest.xml")
    activity = manifest.find("application/activity")
    assert activity is not None
    assert activity.get(ANDROID + "windowSoftInputMode") == "adjustResize"
