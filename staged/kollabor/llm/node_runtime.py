"""Find a usable Node.js and npm when the app starts with a bare PATH (#2667).

Kollab.app launched from the Dock inherits launchd's PATH, so node installed by
nvm, Homebrew, Volta, mise or fnm is invisible to ``#!/usr/bin/env node``.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MIN_NODE_MAJOR = 18
_FIXED_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
_VERSION = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def _exe_name(name: str) -> str:
    return name + ".exe" if sys.platform == "win32" and name == "node" else name


def _usable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _version_key(name: str) -> tuple[int, int, int]:
    match = _VERSION.match(name)
    if not match:
        return (0, 0, 0)
    return tuple(int(part or 0) for part in match.groups())  # type: ignore[return-value]


def _node_major(node: Path) -> int:
    try:
        result = subprocess.run(
            [str(node), "--version"], check=False, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    match = _VERSION.match(result.stdout.strip())
    return int(match.group(1)) if match else 0


def _managed_dirs(home: Path) -> list[Path]:
    """Version-manager bin folders, newest version first within each manager."""
    layouts = (
        (home / ".nvm/versions/node", "bin"),
        (home / ".local/share/mise/installs/node", "bin"),
        (home / ".local/share/fnm/node-versions", "installation/bin"),
        (home / "Library/Application Support/fnm/node-versions", "installation/bin"),
    )
    found: list[Path] = []
    for root, sub in layouts:
        try:
            versions = sorted(
                (p for p in root.iterdir() if p.is_dir()), key=lambda p: _version_key(p.name), reverse=True
            )
        except OSError:
            continue
        found.extend(version / sub for version in versions)
    found.append(home / ".volta/bin")
    return found


def find_node(
    search_path: str | None = None,
    home: Path | None = None,
    fixed_dirs: tuple[str, ...] = _FIXED_DIRS,
) -> str:
    """Return the path of a node >= 18, or "" when none is installed."""
    home = home or Path.home()
    path = os.environ.get("PATH", "") if search_path is None else search_path
    candidates = [Path(entry) for entry in path.split(os.pathsep) if entry]
    candidates += _managed_dirs(home)
    candidates += [Path(entry) for entry in fixed_dirs]
    seen: set[Path] = set()
    for directory in candidates:
        if directory in seen:
            continue
        seen.add(directory)
        node = directory / _exe_name("node")
        if _usable(node) and _node_major(node) >= MIN_NODE_MAJOR:
            return str(node)
    return ""


def find_npm(node_path: str = "", search_path: str | None = None) -> str:
    """Return npm next to the given node, else on the PATH, else ""."""
    names = ("npm.cmd", "npm") if sys.platform == "win32" else ("npm",)
    if node_path:
        for name in names:
            sibling = Path(node_path).parent / name
            if _usable(sibling):
                return str(sibling)
    return shutil.which("npm", path=search_path) or ""
