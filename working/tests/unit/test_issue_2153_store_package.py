"""Store submission plist requirements for issue #2153."""

import plistlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read_plist(relative_path: str) -> dict:
    with (ROOT / relative_path).open("rb") as plist_file:
        return plistlib.load(plist_file)


def test_ios_privacy_manifest_declares_required_api_and_no_collection() -> None:
    manifest = _read_plist("desktop/src-tauri/gen/apple/PrivacyInfo.xcprivacy")

    assert manifest["NSPrivacyTracking"] is False
    assert manifest["NSPrivacyTrackingDomains"] == []
    assert manifest["NSPrivacyCollectedDataTypes"] == []
    assert manifest["NSPrivacyAccessedAPITypes"] == [
        {
            "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryFileTimestamp",
            "NSPrivacyAccessedAPITypeReasons": ["C617.1"],
        }
    ]


def test_ios_info_plist_declares_encryption_exempt_from_documents() -> None:
    """App Store Connect refuses a build whose flag asks for documents Kollab does not need."""
    source_info = _read_plist("desktop/src-tauri/Info.ios.plist")
    generated_info = _read_plist(
        "desktop/src-tauri/gen/apple/kollab-desktop_iOS/Info.plist"
    )
    project = (ROOT / "desktop/src-tauri/gen/apple/project.yml").read_text()

    assert source_info["ITSAppUsesNonExemptEncryption"] is False
    assert generated_info["ITSAppUsesNonExemptEncryption"] is False
    assert "ITSAppUsesNonExemptEncryption: false" in project
    for info in (source_info, generated_info):
        assert "ITSEncryptionExportComplianceCode" not in info
