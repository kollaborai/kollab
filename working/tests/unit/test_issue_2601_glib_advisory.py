from __future__ import annotations

from pathlib import Path
import tomllib


ROOT = Path(__file__).parents[2]
PATCHED_GLIB = (0, 20, 0)


def _version_key(version: str) -> tuple[int, ...]:
    assert all(part.isdigit() for part in version.split(".")), version
    return tuple(int(part) for part in version.split("."))


def test_desktop_lockfile_contains_only_patched_glib_versions() -> None:
    lock = tomllib.loads((ROOT / "desktop/src-tauri/Cargo.lock").read_text())
    versions = [
        package["version"]
        for package in lock["package"]
        if package["name"] == "glib"
    ]

    assert versions, "glib is missing from the desktop Cargo lockfile"
    assert all(_version_key(version) >= PATCHED_GLIB for version in versions), versions
