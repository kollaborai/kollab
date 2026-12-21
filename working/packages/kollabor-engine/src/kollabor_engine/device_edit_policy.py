"""Destination-local policy shared by all of this device's workspace daemons."""

from pathlib import Path

from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.config_utils import get_config_directory


def _policy_path() -> Path:
    return get_config_directory() / "remote-agent-edits"


def remote_edits_allowed() -> bool:
    try:
        return _policy_path().read_text(encoding="ascii") == "on\n"
    except FileNotFoundError:
        return True
    except (OSError, UnicodeError):
        return False


def set_remote_edits_allowed(allowed: bool) -> None:
    path = _policy_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_text_atomic(path, "on\n" if allowed else "off\n")
