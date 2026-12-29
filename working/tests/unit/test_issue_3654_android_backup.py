"""Android does not keep the phone app's data, so a deleted app takes its pairing with it (#3654)."""

import xml.etree.ElementTree as ET
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "desktop/src-tauri/gen/android/app/src/main"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def test_android_makes_no_backup() -> None:
    application = ET.parse(APP / "AndroidManifest.xml").find("application")
    assert application is not None
    assert application.get(ANDROID + "allowBackup") == "false"


def test_a_new_phone_gets_nothing_from_the_old_one() -> None:
    # From Android 12 on, allowBackup does not stop the copy to a new phone. These rules do.
    application = ET.parse(APP / "AndroidManifest.xml").find("application")
    assert application is not None
    assert (
        application.get(ANDROID + "dataExtractionRules") == "@xml/data_extraction_rules"
    )
    rules = ET.parse(APP / "res/xml/data_extraction_rules.xml").getroot()
    for way in ("cloud-backup", "device-transfer"):
        section = rules.find(way)
        assert section is not None, way
        assert section.findall("include") == []
        left_out = {
            (rule.get("domain"), rule.get("path"))
            for rule in section.findall("exclude")
        }
        assert left_out == {
            (folder, ".")
            for folder in (
                "root",
                "file",
                "database",
                "sharedpref",
                "external",
                "device_root",
                "device_file",
                "device_database",
                "device_sharedpref",
            )
        }
