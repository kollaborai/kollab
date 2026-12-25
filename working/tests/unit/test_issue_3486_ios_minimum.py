"""The iPhone app installs only where its web code runs (#3486)."""

from __future__ import annotations

import json
import re
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2] / "desktop/src-tauri"
# A paired phone needs Response.json, which Safari has since iOS 17.0.
MINIMUM = "17.0"


def test_every_ios_project_file_asks_for_ios_17():
    config = json.loads((DESKTOP / "tauri.conf.json").read_text(encoding="utf-8"))
    assert config["bundle"]["iOS"]["minimumSystemVersion"] == MINIMUM
    stated = {
        name: set(
            re.findall(
                pattern, (DESKTOP / "gen/apple" / name).read_text(encoding="utf-8")
            )
        )
        for name, pattern in {
            "project.yml": r"deploymentTarget:\s+iOS: ([\d.]+)",
            "Podfile": r"platform :ios, '([\d.]+)'",
            "kollab-desktop.xcodeproj/project.pbxproj": (
                r"IPHONEOS_DEPLOYMENT_TARGET = ([\d.]+);"
            ),
        }.items()
    }
    assert stated == {name: {MINIMUM} for name in stated}
