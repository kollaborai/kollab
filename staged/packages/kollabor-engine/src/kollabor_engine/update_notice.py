"""This computer's update notice state: the release the user closed, and the release they put off.

The file sits beside config.json, so KOLLAB_CONFIG_DIR and the dev channel move it too. Every browser,
phone included, reads and writes it through the engine's update routes (#3048).
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

REMIND_LATER_SECONDS = 24 * 60 * 60
NOTICE_FILE = "update-notice.json"

# Reads and writes both go through one lock, so a close and a remind-later at the same moment
# cannot lose each other's keys.
_LOCK = threading.Lock()


def notice_path() -> Path:
    from kollabor_config.config_utils import get_config_directory

    return get_config_directory() / NOTICE_FILE


def _read() -> dict[str, object]:
    try:
        data = json.loads(notice_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(state: dict[str, object]) -> None:
    from kollabor_config.atomic_write import write_text_atomic

    path = notice_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write with a random temporary name: two writes at once cannot race on one tmp file.
    write_text_atomic(path, json.dumps(state))


def notice_snapshot(now: float | None = None) -> tuple[str | None, str | None, float | None]:
    """Return the closed and put-off releases, plus the active put-off deadline."""
    with _LOCK:
        state = _read()
    closed = state.get("dismissed_version")
    closed = closed if isinstance(closed, str) and closed else None
    put_off = state.get("remind_version")
    until = state.get("remind_until")
    if not isinstance(put_off, str) or not put_off or isinstance(until, bool) or not isinstance(until, (int, float)):
        return closed, None, None
    current = time.time() if now is None else now
    return closed, put_off if until > current else None, float(until) if until > current else None


def dismiss(version: str) -> None:
    """Keep the notice closed for this release on every browser of this computer."""
    with _LOCK:
        state = _read()
        state["dismissed_version"] = version
        _write(state)


def remind_later(version: str) -> float:
    """Hide the notice for this release for a day. Returns the epoch second it shows again."""
    until = time.time() + REMIND_LATER_SECONDS
    with _LOCK:
        state = _read()
        state["remind_version"] = version
        state["remind_until"] = until
        _write(state)
    return until
