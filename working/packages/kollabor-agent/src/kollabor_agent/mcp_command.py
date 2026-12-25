"""Parse configured MCP subprocess commands across platforms."""

import os
import shlex
import shutil


def split_command(command: str) -> list[str]:
    """Split a configured MCP command into the argv that starts it.

    Windows (#428): POSIX shlex drops backslashes (``C:\\srv`` becomes ``C:srv``), so
    split in Windows mode and drop the quotes around a token. CreateProcess never
    searches PATHEXT, so resolve the program with ``shutil.which`` (``npx`` finds
    ``npx.cmd``).
    """
    if os.name != "nt":
        return shlex.split(command)
    # ponytail: a quote inside a token is not unescaped; parse with CommandLineToArgvW if configs need it.
    parts = [
        (
            part[1:-1]
            if len(part) > 1 and part[0] == part[-1] and part[0] in "\"'"
            else part
        )
        for part in shlex.split(command, posix=False)
    ]
    if parts:
        parts[0] = shutil.which(parts[0]) or parts[0]
    return parts

