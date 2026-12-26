"""Run the separately deployed MCP callback mailbox on loopback only.

This runner does not configure TLS, a reverse proxy, or deployment. Operators
must separately verify that every intermediary suppresses sensitive logging.
"""

import os
import stat
from pathlib import Path

import uvicorn

from .mcp_callback_mailbox import _opaque, create_callback_app


def read_service_secret(path: Path) -> str:
    """Read only an owned, private, non-linked regular file on POSIX."""
    try:
        if os.name == "nt" or not hasattr(os, "O_NOFOLLOW") or not path.is_absolute():
            raise ValueError
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
                or info.st_size > 256
            ):
                raise ValueError
            raw = os.read(fd, 257)
        finally:
            os.close(fd)
        if len(raw) > 256:
            raise ValueError
        secret = raw.decode("ascii").removesuffix("\n")
        if not _opaque(secret):
            raise ValueError
        return secret
    except OSError, ValueError, UnicodeError:
        raise ValueError("Callback service credential is unavailable") from None


def main() -> None:
    try:
        path = Path(os.environ.get("KOLLAB_MCP_CALLBACK_SERVICE_SECRET_FILE", ""))
        raw_port = os.environ.get("KOLLAB_MCP_CALLBACK_PORT", "")
        if not raw_port.isascii() or not raw_port.isdecimal() or len(raw_port) > 5:
            raise ValueError
        port = int(raw_port)
        if not 1 <= port <= 65535:
            raise ValueError
        app = create_callback_app(read_service_secret(path))
    except OSError, ValueError:
        raise SystemExit("Callback service configuration is invalid") from None
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        date_header=False,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
