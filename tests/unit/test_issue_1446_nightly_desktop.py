"""Nightly desktop builds share the runtime version and publishable manifest (#1446)."""

import json
import tomllib
from pathlib import Path

from scripts import desktop_release, nightly_version

NIGHTLY = "0.23.3.dev202612010900"


def test_nightly_stamp_updates_the_tauri_app_version(tmp_path, monkeypatch):
    nightly_version_tree(tmp_path)
    monkeypatch.setattr(nightly_version, "ROOT", tmp_path)

    nightly_version.stamp(tmp_path, NIGHTLY)

    assert tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]["version"] == NIGHTLY
    package = json.loads(
        (tmp_path / nightly_version.FRONTEND_PACKAGE_JSON).read_text()
    )
    assert package["version"] == NIGHTLY
    tauri = json.loads((tmp_path / "desktop/src-tauri/tauri.conf.json").read_text())
    assert tauri["version"] == NIGHTLY


def test_desktop_release_manifest_accepts_the_stamped_nightly_version(
    tmp_path, monkeypatch
):
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nversion = "{NIGHTLY}"\n', encoding="utf-8"
    )
    monkeypatch.setattr(desktop_release, "ROOT", tmp_path)

    assert desktop_release.release_version(NIGHTLY) == NIGHTLY
    names = desktop_release.manifest(NIGHTLY)
    assert f"kollab-desktop-macos-aarch64-{NIGHTLY}.app.zip" in names
    assert f"kollab-desktop-macos-aarch64-{NIGHTLY}.app.zip.sha256" in names


def nightly_version_tree(root: Path) -> None:
    (root / "pyproject.toml").write_text(
        '[project]\nversion = "0.23.2"\n', encoding="utf-8"
    )
    package = root / "packages/kollabor-ai/pyproject.toml"
    package.parent.mkdir(parents=True)
    package.write_text('[project]\nversion = "0.23.2"\n', encoding="utf-8")
    frontend = root / nightly_version.FRONTEND_PACKAGE_JSON
    frontend.parent.mkdir(parents=True)
    frontend.write_text('{\n  "version": "0.23.2"\n}\n', encoding="utf-8")
    tauri = root / "desktop/src-tauri/tauri.conf.json"
    tauri.parent.mkdir(parents=True)
    tauri.write_text('{"version": "0.23.2"}\n', encoding="utf-8")
    apple = root / "desktop/src-tauri/gen/apple"
    (apple / "kollab-desktop_iOS").mkdir(parents=True)
    (apple / "project.yml").write_text(
        "    CFBundleShortVersionString: 0.23.2\n    CFBundleVersion: \"0.23.2\"\n" * 2,
        encoding="utf-8",
    )
    (apple / "kollab-desktop_iOS/Info.plist").write_text(
        "<key>CFBundleShortVersionString</key>\n<string>0.23.2</string>\n"
        "<key>CFBundleVersion</key>\n<string>0.23.2</string>\n",
        encoding="utf-8",
    )

    extension = apple / "NotificationService/Info.plist"
    extension.parent.mkdir(parents=True)
    extension.write_text((apple / "kollab-desktop_iOS/Info.plist").read_text(), encoding="utf-8")
