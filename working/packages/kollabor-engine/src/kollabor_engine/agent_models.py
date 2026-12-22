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


class StoreUnreadable(Exception):
    """The saved picks exist but cannot be read: not the same as an agent that never had one."""


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise StoreUnreadable(f"{path} could not be read ({type(exc).__name__})") from None
    if not isinstance(data, dict):
        raise StoreUnreadable(f"{path} is not a model-pick record")
    return data


def recall(identity: str, workspace: Optional[str]) -> Optional[dict[str, str]]:
    """The agent's last pick, or None when it never had one. Raises StoreUnreadable when the store is damaged."""
    if not identity:
        return None
    path = store_path()
    records = _read(path)
    key = _key(identity, workspace)
    if key not in records:
        return None
    pick = records[key]
    fields = ("profile", "model", "effort")
    if not isinstance(pick, dict) or any(not isinstance(pick.get(field), str) for field in fields):
        raise StoreUnreadable(f"{path} contains a malformed model-pick record")
    if not pick["profile"].strip():
        raise StoreUnreadable(f"{path} contains a malformed model-pick record")
    return {field: pick[field] for field in fields}


def remember(identity: str, workspace: Optional[str], profile: str, model: str, effort: str) -> Optional[str]:
    """Record a pick. Returns None when saved, else why it was not: the pick itself must not fail, but the
    caller says so, since a restart would then lose it. A damaged store is left as found, never overwritten."""
    if not identity or not profile:
        return None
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
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning("could not save the model pick for %s", identity, exc_info=True)
        return f"The model pick could not be saved, so a restart will not keep it: {exc}"
    return None
