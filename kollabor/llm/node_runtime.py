"""Find a usable Node.js and npm when the app starts with a bare PATH (#2667).

Kollab.app launched from the Dock inherits launchd's PATH, so node installed by
nvm, Homebrew, Volta, mise or fnm is invisible to ``#!/usr/bin/env node``.
"""
from __future__ import annotations

import errno
import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from kollabor_config.file_lock import locked_file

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
    candidates.append(home / ".local/share/kollab/node" / NODE_VERSION / ("" if sys.platform == "win32" else "bin"))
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


NODE_VERSION = "v26.15.1"
_NODE_BASE_URL = f"https://nodejs.org/dist/{NODE_VERSION}"
_NODE_CHECKSUMS = {
    "node-v26.15.1-darwin-arm64.tar.gz": "61736b6519adcc3142aba5a7cffe0763cd750f96b58a27ea4c95f109d9fe6515",
    "node-v26.15.1-darwin-x64.tar.gz": "e03baed9ebdf74d98987bff133984d3546458ace517fe6669c6e995ff0c61a32",
    "node-v26.15.1-linux-arm64.tar.gz": "445cbe20f8dd106dabd470c81bcb0f7758684dac81dc2b68dffcb8af6de927b5",
    "node-v26.15.1-linux-x64.tar.gz": "1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd",
    "node-v26.15.1-win-x64.zip": "d2547f11d5f9b9d227c73ae32ce7c47ea9acfdf1fe77421268909c5e0c37de1e",
}


class NodeInstallError(Exception):
    """A private Node installation failed for the given reason."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Node installation failed: {reason}")


def install_node() -> str:
    """Install the pinned Node release privately, returning its executable path."""
    systems = {"Darwin": "darwin", "Linux": "linux", "Windows": "win"}
    machines = {"x86_64": "x64", "AMD64": "x64", "aarch64": "arm64", "arm64": "arm64"}
    system = systems.get(platform.system())
    machine = machines.get(platform.machine())
    suffix = "zip" if system == "win" else "tar.gz"
    archive_name = f"node-{NODE_VERSION}-{system}-{machine}.{suffix}"
    if archive_name not in _NODE_CHECKSUMS:
        raise NodeInstallError("unsupported")
    root = Path.home() / ".local/share/kollab/node"
    target = root / NODE_VERSION
    relative_node = Path("node.exe") if system == "win" else Path("bin/node")
    try:
        root.mkdir(parents=True, exist_ok=True)
        with locked_file(root / ".install.lock"):
            node = target / relative_node
            if _usable(node):
                return str(node)
            if target.exists():
                raise NodeInstallError("failed")
            with tempfile.TemporaryDirectory(prefix=".tmp-", dir=root) as temporary:
                temp = Path(temporary)
                download = temp / archive_name
                digest = hashlib.sha256()
                try:
                    with urllib.request.urlopen(f"{_NODE_BASE_URL}/{archive_name}", timeout=30) as response:
                        with download.open("wb") as output:
                            while chunk := response.read(1024 * 1024):
                                digest.update(chunk)
                                output.write(chunk)
                except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                    raise NodeInstallError("offline") from exc
                if digest.hexdigest() != _NODE_CHECKSUMS[archive_name]:
                    raise NodeInstallError("checksum")
                unpacked = temp / "unpacked"
                unpacked.mkdir()
                if suffix == "zip":
                    with zipfile.ZipFile(download) as archive:
                        for info in archive.infolist():
                            destination = (unpacked / info.filename).resolve()
                            if (
                                not destination.is_relative_to(unpacked.resolve())
                                or stat.S_ISLNK(info.external_attr >> 16)
                            ):
                                raise NodeInstallError("failed")
                        archive.extractall(unpacked)
                else:
                    with tarfile.open(download, "r:gz") as archive:
                        archive.extractall(unpacked, filter="data")
                extracted = unpacked / archive_name.removesuffix(".tar.gz").removesuffix(".zip")
                if not _usable(extracted / relative_node):
                    raise NodeInstallError("failed")
                extracted.rename(target)
                return str(node)
    except NodeInstallError:
        raise
    except OSError as exc:
        raise NodeInstallError("no_space" if exc.errno == errno.ENOSPC else "failed") from exc
    except (tarfile.TarError, zipfile.BadZipFile, ValueError) as exc:
        raise NodeInstallError("failed") from exc
    except Exception as exc:
        raise NodeInstallError("failed") from exc
