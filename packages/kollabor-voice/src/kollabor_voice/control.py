"""Standard-library-only device service protocol and paths."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import tempfile
import time
from pathlib import Path

PROTOCOL = 1
LEASE_SECONDS = 3.0
# While a voiceprint is recorded. A busy computer can freeze a chat for longer than 3 s, and the reading would be lost.
RECORDING_LEASE_SECONDS = 15.0
# A room in the web UI never holds this computer's microphone, and a newer chat takes voice at once either way.
# So a room on a busy computer may stand still for up to a minute and lose nothing (#3504).
ROOM_LEASE_SECONDS = 60.0
MAX_REQUEST = 128 * 1024
# The engine to a room that wants a link to another computer: it is on, and its voice service only starts (#904).
VOICE_STARTING = "voice_starting"


def service_root() -> Path:
    return Path(os.environ.get("KOLLAB_VOICE_ROOT", "~/.kollab/voice")).expanduser()


def prepare_root(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)


def socket_path(root: Path) -> Path:
    path = root / "service.sock"
    if len(os.fsencode(path)) >= 100:
        raise RuntimeError("Voice data path is too long for a local socket")
    return path


def link_socket_path(root: Path) -> Path:
    """Where a room on another of the person's computers comes in (speech_link.py)."""
    return root / "link.sock"


def want_setup(root: Path) -> None:
    """Whoever waits for the voice setup says so again and again; the setup ends when nobody does (#2975)."""
    with contextlib.suppress(OSError):  # no voice folder: nothing to wait for
        (root / "wanted").touch()


STOPPED_SECONDS = 2.0  # whoever waits says so every second


def stop_setup(root: Path) -> None:
    """End the voice setup now, unless somebody else still waits for it and says so again (#2976)."""
    (root / "wanted").unlink(missing_ok=True)


class SetupWanted:
    """True until want_setup has been silent for that long, or until stop_setup. The computer's sleep does not count."""

    def __init__(self, root: Path, seconds: float):
        self.path, self.seconds = root / "wanted", seconds
        self.mark, self.since, self.patience = None, time.monotonic(), seconds

    def __call__(self) -> bool:
        try:
            mark = self.path.stat().st_mtime_ns
        except OSError:
            mark = None
        if mark != self.mark:
            self.mark, self.since = mark, time.monotonic()
            self.patience = self.seconds if mark else min(self.seconds, STOPPED_SECONDS)
        return time.monotonic() - self.since < self.patience


def end_setup_processes() -> None:
    """End every process of this setup, such as its installer. VoiceClient.launch gives them a group of their own."""
    if os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGTERM)


def atomic_json(path: Path, value: dict) -> None:
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(value, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def manifest() -> dict:
    return json.loads(Path(__file__).with_name("manifest.json").read_text())


def install_identity() -> dict:
    """Which kollabor_voice this process runs: its directory and a digest of its code.

    The service imports this package from the Kollab that started it and keeps
    that code until it exits, so a different digest means other code is installed.
    """
    package = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(package.glob("*.py")) + [package / "manifest.json"]:
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return {"path": str(package), "code": digest.hexdigest()[:16]}


class VoiceError(RuntimeError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
