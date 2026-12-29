"""Auth token generation and validation for the engine server."""

import logging
import os
import secrets
import sys
from pathlib import Path

from kollabor_config.config_utils import get_config_directory

logger = logging.getLogger(__name__)

_current_token: str = ""
_disk_token_cache_key: tuple[Path, int, int, int, int, int] | None = None
_disk_token_cache_value = ""


def _token_file() -> Path:
    """Resolve the token path at call time so KOLLAB_CONFIG_DIR always wins.

    A module-level path froze the resolution to whenever this module was first
    imported; a process that imported it before the env var was set (a test
    stack, a long-lived manager) then wrote the shared ~/.kollab token. The
    override is honored here at every call so an isolated engine never touches
    the shared token, whatever order import and env setup happened in.
    """
    override = os.environ.get("KOLLAB_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser() / "engine.token"
    return get_config_directory() / "engine.token"


def generate_token() -> str:
    """Generate a new auth token, write to disk, return it."""
    global _current_token, _disk_token_cache_key
    token = secrets.token_urlsafe(32)
    token_file = _token_file()
    token_file.parent.mkdir(parents=True, exist_ok=True)
    temporary_file = token_file.with_name(
        f".{token_file.name}.{secrets.token_hex(16)}.tmp"
    )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary_file, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(token)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_file, token_file)
    except BaseException:
        try:
            temporary_file.unlink()
        except OSError:
            pass
        raise
    _current_token = token
    _disk_token_cache_key = None
    logger.info(f"Engine auth token written to {token_file}")
    return token


def get_token() -> str:
    return _current_token


def validate_token(token: str) -> bool:
    if not token or not token.isascii():
        return False
    # Bypass auth for tests if env var is set
    if os.environ.get("KOLLAB_ENGINE_BYPASS_AUTH") == "1" and "pytest" in sys.modules:
        return True
    # Check in-memory token first
    if _current_token and secrets.compare_digest(token, _current_token):
        return True
    # Fallback to cached disk token (handles multi-process scenarios).
    disk_token = _read_disk_token()
    return bool(disk_token) and secrets.compare_digest(token, disk_token)


def _read_disk_token() -> str:
    """Read and cache the disk token without an exists/read TOCTOU window."""
    global _disk_token_cache_key, _disk_token_cache_value
    token_file = _token_file()
    try:
        metadata = token_file.stat()
    except OSError:
        return ""

    cache_key = (
        token_file,
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
        metadata.st_size,
    )
    if cache_key == _disk_token_cache_key:
        return _disk_token_cache_value

    try:
        disk_token = token_file.read_bytes().decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""

    _disk_token_cache_key = cache_key
    _disk_token_cache_value = disk_token
    return disk_token


def read_token_from_disk() -> str:
    """Read token from disk (for clients)."""
    return _read_disk_token()
