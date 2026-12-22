"""Issue #2097: generated iOS versions participate in the release parity gate."""

from __future__ import annotations

import importlib.util
import json
import plistlib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_version_parity.py"
spec = importlib.util.spec_from_file_location("check_version_parity_2097", SCRIPT)
check_version_parity = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(check_version_parity)

NIGHTLY_SCRIPT = SCRIPT.parents[1] / "scripts" / "nightly_version.py"
nightly_spec = importlib.util.spec_from_file_location("nightly_version_2097", NIGHTLY_SCRIPT)
nightly_version = importlib.util.module_from_spec(nightly_spec)
assert nightly_spec.loader is not None
nightly_spec.loader.exec_module(nightly_version)

VERSION = "0.29.1"


def _fixture(root: Path) -> Path:
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "kollab"\nversion = "{VERSION}"\n', encoding="utf-8"
    )
    (root / "packages/pkg/pyproject.toml").parent.mkdir(parents=True)
    (root / "packages/pkg/pyproject.toml").write_text(
        f'[project]\nname = "pkg"\nversion = "{VERSION}"\n', encoding="utf-8"
    )
    frontend = root / "packages/kollabor-webui/frontend/package.json"
    frontend.parent.mkdir(parents=True)
    frontend.write_text(json.dumps({"version": VERSION}, indent=2), encoding="utf-8")
    tauri = root / "desktop/src-tauri/tauri.conf.json"
    tauri.parent.mkdir(parents=True)
    tauri.write_text(json.dumps({"version": VERSION}), encoding="utf-8")
    project = root / "desktop/src-tauri/gen/apple/project.yml"
    project.parent.mkdir(parents=True)
    project.write_text(
        "targets:\n  kollab-desktop_iOS:\n    info:\n      properties:\n"
        f"        CFBundleShortVersionString: {VERSION}\n"
        f'        CFBundleVersion: "{VERSION}"\n',
        encoding="utf-8",
    )
    plist = root / "desktop/src-tauri/gen/apple/kollab-desktop_iOS/Info.plist"
    plist.parent.mkdir(parents=True)
    with plist.open("wb") as output:
        plistlib.dump(
            {"CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION}, output
        )
    return root


@pytest.mark.parametrize(
    ("surface", "expected_names"),
    [
        (
            "project.yml",
            [
                "desktop iOS project.yml CFBundleShortVersionString",
                "desktop iOS project.yml CFBundleVersion",
            ],
        ),
        (
            "Info.plist",
            [
                "desktop iOS Info.plist CFBundleShortVersionString",
                "desktop iOS Info.plist CFBundleVersion",
            ],
        ),
    ],
)
def test_generated_ios_versions_fail_parity_when_they_drift(
    tmp_path: Path, surface: str, expected_names: list[str]
) -> None:
    root = _fixture(tmp_path)
    if surface == "project.yml":
        path = root / "desktop/src-tauri/gen/apple/project.yml"
        path.write_text(path.read_text(encoding="utf-8").replace(VERSION, "0.18.5"), encoding="utf-8")
    else:
        path = root / "desktop/src-tauri/gen/apple/kollab-desktop_iOS/Info.plist"
        with path.open("wb") as output:
            plistlib.dump(
                {"CFBundleShortVersionString": "0.18.5", "CFBundleVersion": "0.18.5"},
                output,
            )

    versions = check_version_parity.collect_versions(root)
    assert check_version_parity.find_drift(VERSION, versions) == [
        f"{name}: 0.18.5 != {VERSION}" for name in expected_names
    ]


def test_nightly_stamp_updates_both_generated_ios_files(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    nightly = "0.30.0.dev202612111340"

    nightly_version.stamp(root, nightly)

    project = root / "desktop/src-tauri/gen/apple/project.yml"
    assert check_version_parity.ios_project_version(project, "CFBundleShortVersionString") == nightly
    assert check_version_parity.ios_project_version(project, "CFBundleVersion") == nightly
    plist = root / "desktop/src-tauri/gen/apple/kollab-desktop_iOS/Info.plist"
    assert check_version_parity.ios_info_plist_version(plist, "CFBundleShortVersionString") == nightly
    assert check_version_parity.ios_info_plist_version(plist, "CFBundleVersion") == nightly
