"""Shared paths for local Hub endpoints."""

import hashlib
import os
from os import environ
from pathlib import Path

from .config_utils import get_config_directory, is_dev_runtime


def hub_socket_root() -> Path:
    """Return the common local endpoint root without creating it."""
    override = environ.get("KOLLAB_HUB_SOCKET_ROOT")
    if override:
        return Path(override)
    if os.name == "nt":
        return get_config_directory() / "hub-sockets"
    # Keep Unix socket paths short enough for macOS.
    channel = "-dev" if is_dev_runtime() else ""
    return Path(f"/tmp/kollabor-hub{channel}-{os.getuid()}")


def hub_project_socket_key(project_path: str | Path) -> str:
    """Return the short stable key used to scope local Hub runtime files."""
    project_id = os.path.normcase(str(Path(project_path).resolve()))  # Windows ignores upper and lower case
    return hashlib.sha256(os.fsencode(project_id)).hexdigest()[:12]
