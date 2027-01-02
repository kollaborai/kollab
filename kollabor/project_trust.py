"""Which files of a project folder may start programs on this computer.

A project folder can come from anyone: a clone, a download, a pull request.
A file in it that can start a program counts only after the person allowed
exactly this content in this folder. The list lives outside the project, in
the person's own configuration folder.
"""

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict

from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.config_utils import get_config_directory
from kollabor_config.file_lock import locked_file

logger = logging.getLogger(__name__)


def _store() -> Path:
    return get_config_directory() / "trusted_folders.json"


def _read() -> Dict[str, Dict[str, str]]:
    """The saved list. One that is missing or broken trusts nothing."""
    try:
        data: Any = json.loads(_store().read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.warning("Cannot read the list of trusted folders: %s", error)
        return {}
    if not isinstance(data, dict):
        return {}
    return {folder: files for folder, files in data.items() if isinstance(files, dict)}


def is_trusted(folder: Path, name: str, content: bytes) -> bool:
    """Whether the person allowed this file of this folder with this content.

    The folder is part of the key: the same hooks.json in another folder starts
    that folder's scripts.
    """
    saved = _read().get(os.path.realpath(folder), {}).get(name)
    return saved == hashlib.sha256(content).hexdigest()


def trust(folder: Path, name: str, content: bytes) -> None:
    """Remember that the person allowed this file of this folder as it is now."""
    store = _store()
    store.parent.mkdir(parents=True, exist_ok=True)
    with locked_file(store.with_suffix(".lock"), private=True):
        data = _read()
        data.setdefault(os.path.realpath(folder), {})[name] = hashlib.sha256(
            content
        ).hexdigest()
        write_text_atomic(store, json.dumps(data, indent=2, sort_keys=True) + "\n")
