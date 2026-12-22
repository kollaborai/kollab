"""Nightly desktop builds need a distinct install and runtime identity."""

import json

from scripts import nightly_version
from tests.unit.test_issue_1446_nightly_desktop import nightly_version_tree

NIGHTLY = "0.23.3.dev202612010900"


def test_nightly_stamp_separates_desktop_identity_from_stable(tmp_path, monkeypatch):
    nightly_version_tree(tmp_path)
    monkeypatch.setattr(nightly_version, "ROOT", tmp_path)

    nightly_version.stamp(tmp_path, NIGHTLY)

    tauri = json.loads((tmp_path / "desktop/src-tauri/tauri.conf.json").read_text())
    assert tauri["productName"] == "Kollab Nightly"
    assert tauri["identifier"] == "ai.kollabor.kollab.nightly"
    assert tauri["version"] == NIGHTLY
