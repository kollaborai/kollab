"""Android 11 and lower must not transfer phone pairing data (#3654)."""

import xml.etree.ElementTree as ET
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "desktop/src-tauri/gen/android/app/src/main"
ANDROID = "{http://schemas.android.com/apk/res/android}"
DOMAINS = {
    "root",
    "file",
    "database",
    "sharedpref",
    "external",
    "device_root",
    "device_file",
    "device_database",
    "device_sharedpref",
}


def test_android_11_and_lower_exclude_all_app_data() -> None:
    application = ET.parse(APP / "AndroidManifest.xml").find("application")
    assert application is not None
    assert application.get(ANDROID + "fullBackupContent") == "@xml/backup_rules"
    rules = ET.parse(APP / "res/xml/backup_rules.xml").getroot()
    assert rules.tag == "full-backup-content"
    assert rules.findall("include") == []
    assert {
        (rule.get("domain"), rule.get("path")) for rule in rules.findall("exclude")
    } == {(domain, ".") for domain in DOMAINS}
