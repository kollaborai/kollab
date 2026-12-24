"""Canonical runtime paths, shared with the model-free relay artifact.

Keep this module stdlib-only: resolving a state location must not load the
configuration services or change the caller's environment.
"""

import os
from pathlib import Path

APP_CONFIG_DIR_NAME = ".kollab"
DEV_CONFIG_DIR_NAME = ".kollab-dev"


def is_dev_runtime() -> bool:
    """Whether this process is running in Kollab's isolated dev channel."""
    return os.environ.get("KOLLAB_RUNTIME_CHANNEL", "").strip().lower() == "dev"


def get_config_directory() -> Path:
    """Resolve the same global root before and after dev-home preparation."""
    override = os.environ.get("KOLLAB_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if is_dev_runtime():
        original_home = Path(os.environ.get("KOLLAB_RUNTIME_ORIGINAL_HOME") or Path.home())
        return original_home / DEV_CONFIG_DIR_NAME / APP_CONFIG_DIR_NAME
    return Path.home() / APP_CONFIG_DIR_NAME


def get_local_config_directory(project_path: Path | None = None) -> Path:
    """Resolve project state in the selected channel."""
    directory_name = DEV_CONFIG_DIR_NAME if is_dev_runtime() else APP_CONFIG_DIR_NAME
    return (project_path or Path.cwd()) / directory_name
