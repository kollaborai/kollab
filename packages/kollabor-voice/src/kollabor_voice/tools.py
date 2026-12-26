"""livekit-server and uv: the two programs voice needs that do not come with Kollab (#3268).

A copy on the PATH wins. Otherwise Kollab gets the build pinned in manifest.json, checks its size and sha256, and
keeps it in <voice root>/tools. Nobody opens a terminal, and nothing outside Kollab's own folder changes.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import file_lock
from .assets import download
from .control import manifest, prepare_root, service_root

logger = logging.getLogger(__name__)
MACHINES = {"aarch64": "arm64", "amd64": "x86_64"}


def system() -> str:
    """This computer as manifest.json names it, for example darwin-arm64."""
    machine = platform.machine().lower()
    return f"{sys.platform}-{MACHINES.get(machine, machine)}"


def can_have_rooms() -> bool:
    """Whether a talk can take place in the web UI of this computer, wherever it is heard and spoken (#904)."""
    return system() in manifest()["tools"]["livekit-server"]["builds"]


def _own_copy(name: str, root: Path) -> Path:
    return root / "tools" / f"{name}-{manifest()['tools'][name]['version']}" / name


def find_tool(name: str, root: Path | None = None) -> str | None:
    """The program on the PATH, else the copy Kollab installed, else None."""
    return shutil.which(name) or shutil.which(_own_copy(name, root or service_root()))


def ensure_tool(name: str, root: Path, wanted: Callable[[], bool] = lambda: True) -> str:
    """find_tool, after installing the pinned build when there is no copy yet. Errors are for the person to read."""
    found = find_tool(name, root)
    if found:
        return found
    target = _own_copy(name, root)
    logger.warning("%s is not on the PATH (%s) and not at %s. Installing it.", name, os.environ.get("PATH"), target)
    build = manifest()["tools"][name]["builds"].get(system())
    if build is None:
        raise RuntimeError("Voice does not run on this computer.")
    prepare_root(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with file_lock.locked_file(target.parent / "lock"):  # two Kollabs can start voice at the same moment
        if not target.exists():
            staging = target.parent / "new"
            shutil.rmtree(staging, ignore_errors=True)  # a setup that was killed leaves one
            staging.mkdir()
            try:
                _install(name, build, staging, wanted)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
    return str(target)


def _install(name: str, build: dict, staging: Path, wanted: Callable[[], bool]) -> None:
    if not wanted():
        raise InterruptedError("Voice setup stopped.")

    def step(_done: int, _total: int) -> None:
        if not wanted():
            raise InterruptedError("Voice setup stopped.")

    archive = staging / "archive"
    try:
        headers = {}
        if "token" in build:  # Homebrew's registry gives everybody one
            with urllib.request.urlopen(build["token"], timeout=30) as response:
                headers["Authorization"] = "Bearer " + json.load(response)["token"]
        download(build["url"], archive, {**build, "name": name}, step, headers)
    except InterruptedError:
        raise
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        logger.warning("Could not download %s: %s", name, exc)
        if getattr(exc, "errno", None) == errno.ENOSPC:
            raise RuntimeError("The disk of this computer is full. Make room, then try again.") from exc
        raise RuntimeError(
            "Kollab could not download voice support. Check the internet connection, then try again."
        ) from exc
    with tarfile.open(archive) as bundle:
        for member in bundle:
            file = Path(member.name).name
            if member.isfile() and file in {name, "LICENSE", "NOTICE"}:
                source = bundle.extractfile(member)
                assert source is not None  # it is a file
                with source, (staging / file).open("wb") as out:
                    shutil.copyfileobj(source, out)
    program = staging / name
    program.chmod(0o755)
    try:
        subprocess.run([program, "--version"], check=True, timeout=60, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("%s does not run here: %s", name, exc)
        raise RuntimeError("Voice does not run on this computer.") from exc
    for file in ("LICENSE", "NOTICE", name):  # the program last: once it is there, the install is complete
        if (staging / file).exists():
            (staging / file).replace(staging.parent / file)
