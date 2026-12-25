"""The iPhone's camera prompt names everything the camera is used for (#3338)."""

import plistlib
from pathlib import Path

import pytest

TAURI = Path(__file__).resolve().parents[2] / "desktop" / "src-tauri"


@pytest.mark.parametrize(
    "plist", ["Info.ios.plist", "gen/apple/kollab-desktop_iOS/Info.plist"]
)
def test_the_camera_prompt_names_pairing_and_attached_photos(plist):
    text = plistlib.loads((TAURI / plist).read_bytes())["NSCameraUsageDescription"]
    assert "QR code" in text
    assert "photos you attach" in text
