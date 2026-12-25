"""Cross-process connection leases for a single remote MCP identity.

A removal guard excludes new connections while it checks every connection slot.
The guard is only a primitive: callers must acquire a slot before reading any
credentials and retain it until the connection has actually stopped.
"""

import asyncio
import hashlib
import os
import stat
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from kollabor_config.file_lock import try_lock


class MCPConnectionBusy(RuntimeError):
    """Another connection is still using this server identity."""


class MCPConnectionLease:
    """A process-owned slot that can be transferred to a connection."""

    def __init__(self, fd: int):
        self._fd: int | None = fd

    def close(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)


class MCPConnectionRegistry:
    """Allocate process-owned slots without deleting or reusing locked files."""

    MAX_CONNECTIONS = 64

    def __init__(self, root: Path, server_name: str, server_url: str):
        identity = hashlib.sha256(f"{server_name}\0{server_url}".encode()).hexdigest()
        self._directory = Path(root) / f"mcp-connections-{identity}"

    def _prepare(self) -> None:
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self._directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or (os.name != "nt" and (
            info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
        )):
            raise RuntimeError("MCP connection coordination is unavailable")

    def _open(self, name: str) -> int:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self._directory / name, flags, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (os.name != "nt" and (
                info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
            )):
                raise RuntimeError("MCP connection coordination is unavailable")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _try_open_locked(self, name: str) -> int | None:
        fd = self._open(name)
        try:
            if try_lock(fd):
                return fd
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)
        return None

    @asynccontextmanager
    async def _gate(self, *, wait: bool = True) -> AsyncIterator[None]:
        self._prepare()
        fd = self._open("gate.lock")
        try:
            while not try_lock(fd):
                if not wait:
                    raise MCPConnectionBusy("MCP connection settings are busy")
                await asyncio.sleep(0.05)
            yield
        finally:
            os.close(fd)

    async def acquire(self) -> MCPConnectionLease:
        slot = None
        try:
            async with self._gate(wait=False):
                for number in range(self.MAX_CONNECTIONS):
                    fd = self._try_open_locked(f"slot-{number:02d}.lock")
                    if fd is not None:
                        slot = fd
                        break
                if slot is None:
                    raise MCPConnectionBusy("Too many active MCP connections")
            lease = MCPConnectionLease(slot)
            slot = None
            return lease
        except BaseException:
            if slot is not None:
                os.close(slot)
            raise

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[None]:
        lease = await self.acquire()
        try:
            yield
        finally:
            lease.close()

    @asynccontextmanager
    async def forget_guard(self) -> AsyncIterator[None]:
        """Exclude new connections and refuse removal while any slot is in use."""
        slots: list[int] = []
        async with self._gate():
            try:
                for number in range(self.MAX_CONNECTIONS):
                    fd = self._try_open_locked(f"slot-{number:02d}.lock")
                    if fd is None:
                        raise MCPConnectionBusy("Disconnect active MCP sessions before removing sign-in")
                    slots.append(fd)
                yield
            finally:
                for fd in slots:
                    os.close(fd)
