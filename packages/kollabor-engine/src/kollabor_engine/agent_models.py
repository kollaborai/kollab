"""The model and effort last picked for an agent, kept so a restart or sidebar Start brings it back (#2312).

The store at ``~/.kollab/hub/agent-models.json`` maps ``<folder>\\n<identity>`` to the pick
(``profile``, ``model``, ``effort``). Only an explicit pick writes it; a session that starts on a
profile default never does, so the record is always what the user chose.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from kollabor_config.config_utils import get_config_directory
from kollabor_config.file_lock import lock, unlock

STORE_FILE = "agent-models.json"
MAX_RECORDS = 512
_THREAD_LOCK = threading.Lock()


def store_path() -> Path:
    return get_config_directory() / "hub" / STORE_FILE


def _key(identity: str, workspace: Optional[str]) -> str:
    folder = os.path.realpath(workspace) if workspace else ""
    return f"{folder}\n{identity}"


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def recall(identity: str, workspace: Optional[str]) -> Optional[dict[str, str]]:
    """The agent's last pick, or None when it never had one."""
    if not identity:
        return None
    pick = _read(store_path()).get(_key(identity, workspace))
    if not isinstance(pick, dict) or not pick.get("profile"):
        return None
    return {k: str(pick.get(k) or "") for k in ("profile", "model", "effort")}


def remember(identity: str, workspace: Optional[str], profile: str, model: str, effort: str) -> None:
    """Record a pick. Never raises: a store that cannot be written must not fail the pick itself."""
    if not identity or not profile:
        return
    path = store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _THREAD_LOCK:
            guard = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
            lock(guard)
            try:
                records = _read(path)
                records.pop(_key(identity, workspace), None)  # newest last, so the cap drops the oldest
                records[_key(identity, workspace)] = {"profile": profile, "model": model or "", "effort": effort or ""}
                while len(records) > MAX_RECORDS:
                    records.pop(next(iter(records)))
                fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
                with os.fdopen(fd, "w") as out:
                    json.dump(records, out)
                os.replace(tmp, path)
            finally:
                unlock(guard)
                os.close(guard)
    except Exception:  # ponytail: best effort; a failed save costs one restore, not the pick
        import logging

        logging.getLogger(__name__).warning("could not save the model pick for %s", identity, exc_info=True)
