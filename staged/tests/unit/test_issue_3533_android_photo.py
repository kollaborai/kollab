"""The Android app can open the camera, and keeps none of its photos (#3533)."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "desktop/src-tauri/gen/android/app/src/main"
NAME = "{http://schemas.android.com/apk/res/android}name"


def test_the_app_may_ask_which_camera_the_phone_has():
    # Since Android 11 an app sees another app only when its manifest says what it looks for. Without this the web view
    # finds no camera and opens the photo library instead.
    manifest = ET.parse(APP / "AndroidManifest.xml")
    asked = [action.get(NAME) for action in manifest.findall("./queries/intent/action")]
    assert "android.media.action.IMAGE_CAPTURE" in asked


def test_photos_of_an_earlier_start_are_deleted():
    # The web view writes every photo from the camera to this folder and never deletes one.
    source = (APP / "java/ai/kollabor/kollab/MainActivity.kt").read_text(encoding="utf-8")
    start = re.search(r"override fun onCreate\([^)]*\) \{(.*?)\n  \}", source, re.S)
    delete = "getExternalFilesDir(Environment.DIRECTORY_PICTURES)?.listFiles()?.forEach { it.delete() }"
    assert start and delete in start.group(1)
