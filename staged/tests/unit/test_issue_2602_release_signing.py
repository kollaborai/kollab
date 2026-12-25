"""Release runs sign and notarize the macOS desktop apps (#2602)."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def events(document):
    # PyYAML reads the bare key `on` as True.
    return document.get("on", document.get(True))


def secrets_read_by_binaries():
    text = (WORKFLOWS / "binaries.yml").read_text(encoding="utf-8")
    return set(re.findall(r"\$\{\{ secrets\.(APPLE_[A-Z_]+) \}\}", text))


def test_publish_selects_developer_id_signing():
    call = workflow("publish.yml")["jobs"]["binaries"]
    assert call["with"]["apple_signing_mode"] == "developer-id"


def test_publish_passes_every_apple_secret_binaries_reads():
    read = secrets_read_by_binaries()
    assert {"APPLE_CERTIFICATE", "APPLE_SIGNING_IDENTITY", "APPLE_TEAM_ID"} <= read
    passed = workflow("publish.yml")["jobs"]["binaries"]["secrets"]
    assert passed != "inherit"
    assert set(passed) == read
    for name in read:
        assert passed[name] == f"${{{{ secrets.{name} }}}}"


def test_binaries_declares_the_signing_input_and_secrets_for_callers():
    call = events(workflow("binaries.yml"))["workflow_call"]
    mode = call["inputs"]["apple_signing_mode"]
    assert mode["type"] == "string"
    assert mode["default"] == "unsigned"
    assert mode.get("required", False) is False
    declared = call["secrets"]
    assert set(declared) == secrets_read_by_binaries()
    assert all(spec["required"] is False for spec in declared.values())


def test_nightly_stays_unsigned():
    call = workflow("nightly.yml")["jobs"]
    binaries = next(
        job
        for job in call.values()
        if job.get("uses") == "./.github/workflows/binaries.yml"
    )
    assert binaries.get("with", {}).get("apple_signing_mode", "unsigned") == "unsigned"
    assert "secrets" not in binaries


def test_release_notes_no_longer_call_macos_unsigned():
    source = (ROOT / "scripts" / "release_publish.py").read_text(encoding="utf-8")
    assert "macOS and Windows desktop installers are unsigned" not in source
    assert "Control-click" not in source
    assert "More info, then Run anyway" in source
