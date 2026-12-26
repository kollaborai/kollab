"""Private, exclusively owned records for interrupted MCP authorization.

The broker verifies the daemon generation and remote acknowledgements before
marking either side settled. Records deliberately have no credential fields.
"""

import copy
import json
import math
import os
import re
import secrets
import stat
import threading
from pathlib import Path
from typing import Any

from kollabor_config import private_fs
from kollabor_config.file_lock import try_lock, unlock

_MAX_BYTES = 131072
_MAX_RECORDS = 128
_FIELDS = {
    "operation_id", "session_id", "server_identity", "agent_id", "pid", "started_at",
    "service_identity", "state_digest", "daemon_settled", "mailbox_settled",
}


class RecoveryJournalError(RuntimeError):
    """The journal cannot safely record or recover authorization state."""


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise RecoveryJournalError("MCP recovery journal is invalid")
        result[key] = value
    return result


def _valid_id(value: Any, *, minimum: int = 1) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) is not None and len(value) >= minimum


def _digest(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _validate(records: Any) -> None:
    if not isinstance(records, list) or len(records) > _MAX_RECORDS:
        raise RecoveryJournalError("MCP recovery journal is invalid")
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != _FIELDS:
            raise RecoveryJournalError("MCP recovery journal is invalid")
        operation = record["operation_id"]
        started = record["started_at"]
        if (
            not _valid_id(operation, minimum=20) or operation in seen
            or not _valid_id(record["session_id"]) or not _valid_id(record["agent_id"])
            or not _digest(record["server_identity"]) or not _digest(record["service_identity"])
            or type(record["pid"]) is not int or record["pid"] <= 0
            or type(started) not in (int, float) or not 0 < started <= 253402300799
            or not math.isfinite(started)
            or (record["state_digest"] is not None and not _digest(record["state_digest"]))
            or type(record["daemon_settled"]) is not bool or type(record["mailbox_settled"]) is not bool
            or (record["state_digest"] is None and not record["mailbox_settled"])
        ):
            raise RecoveryJournalError("MCP recovery journal is invalid")
        seen.add(operation)


class MCPRecoveryJournal:
    """Hold one process lock and persist bounded non-secret cleanup metadata."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self._lock_path = self.directory / "journal.lock"
        self._state_path = self.directory / "journal.json"
        self._fd: int | None = None
        self._dir_fd: int | None = None
        self._records: list[dict[str, Any]] = []
        self._guard = threading.RLock()
        self._poisoned = False

    def __enter__(self) -> "MCPRecoveryJournal":
        with self._guard:
            if self._fd is not None:
                raise RecoveryJournalError("MCP recovery journal is already open")
            # Windows directory durability has not yet been established.
            if os.name == "nt":
                raise RecoveryJournalError("MCP recovery journal is unavailable on this platform")
            fd = None
            directory_fd = None
            locked = False
            try:
                private_fs.check_private_dir(self.directory.parent)
                self.directory.mkdir(mode=0o700, exist_ok=True)
                private_fs.check_private_dir(self.directory)
                if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
                    raise RecoveryJournalError("MCP recovery journal is unavailable on this platform")
                directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                self._dir_fd = directory_fd
                fd = private_fs.open_nofollow(
                    "journal.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0),
                    0o600, dir_fd=directory_fd,
                )
                self._check_file(fd, self._lock_path)
                if not try_lock(fd):
                    raise RecoveryJournalError("MCP recovery journal is busy")
                locked = True
                self._fd = fd
                self._poisoned = False
                self._check_lock()
                self._records = self._read()
                return self
            except BaseException as exc:
                self._fd = None
                self._dir_fd = None
                try:
                    if fd is not None:
                        try:
                            if locked:
                                unlock(fd)
                        finally:
                            os.close(fd)
                finally:
                    if directory_fd is not None:
                        os.close(directory_fd)
                if isinstance(exc, RecoveryJournalError) or not isinstance(exc, Exception):
                    raise
                raise RecoveryJournalError("MCP recovery journal is unavailable") from None

    def __exit__(self, *_args: Any) -> None:
        with self._guard:
            fd, self._fd = self._fd, None
            directory_fd, self._dir_fd = self._dir_fd, None
            try:
                if fd is not None:
                    try:
                        unlock(fd)
                    finally:
                        os.close(fd)
            finally:
                if directory_fd is not None:
                    os.close(directory_fd)

    @staticmethod
    def _check_file(fd: int, path: Path) -> None:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not private_fs.owned_private(path, info):
            raise RecoveryJournalError("MCP recovery journal is unavailable")

    def _check_lock(self) -> None:
        if self._fd is None or self._dir_fd is None or self._poisoned:
            raise RecoveryJournalError("MCP recovery journal is unavailable")
        try:
            private_fs.check_private_dir(self.directory)
            directory = os.lstat(self.directory)
            opened_directory = os.fstat(self._dir_fd)
            if ((directory.st_dev, directory.st_ino) != (opened_directory.st_dev, opened_directory.st_ino)
                    or not stat.S_ISDIR(opened_directory.st_mode)
                    or not private_fs.owned_private(self.directory, opened_directory)):
                raise RecoveryJournalError("MCP recovery journal is unavailable")
            current = os.stat("journal.lock", dir_fd=self._dir_fd, follow_symlinks=False)
            opened = os.fstat(self._fd)
            if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                    or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)):
                raise RecoveryJournalError("MCP recovery journal is unavailable")
            self._check_file(self._fd, self._lock_path)
        except OSError:
            raise RecoveryJournalError("MCP recovery journal is unavailable") from None

    def _read(self) -> list[dict[str, Any]]:
        try:
            fd = private_fs.open_nofollow(
                "journal.json", os.O_RDONLY | getattr(os, "O_NONBLOCK", 0), dir_fd=self._dir_fd,
            )
        except FileNotFoundError:
            return []
        except OSError:
            raise RecoveryJournalError("MCP recovery journal is unavailable") from None
        try:
            self._check_file(fd, self._state_path)
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise RecoveryJournalError("MCP recovery journal is invalid")
        finally:
            os.close(fd)
        try:
            document = json.loads(raw, object_pairs_hook=_unique_pairs,
                                  parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            if (not isinstance(document, dict) or set(document) != {"version", "records"}
                    or type(document["version"]) is not int or document["version"] != 1):
                raise ValueError
            _validate(document["records"])
            return document["records"]
        except (ValueError, UnicodeError, RecursionError):
            raise RecoveryJournalError("MCP recovery journal is invalid") from None

    def _write(self, records: list[dict[str, Any]]) -> None:
        _validate(records)
        raw = json.dumps({"version": 1, "records": records}, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        if len(raw) > _MAX_BYTES:
            raise RecoveryJournalError("MCP recovery journal is full")
        temporary = None
        try:
            # Refuse a replaced or malformed existing file before publishing.
            self._check_lock()
            if self._read() != self._records:
                raise RecoveryJournalError("MCP recovery journal changed unexpectedly")
            temporary_name = f".journal-{secrets.token_hex(16)}.tmp"
            fd = private_fs.open_nofollow(
                temporary_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0),
                0o600, dir_fd=self._dir_fd,
            )
            temporary = temporary_name
            try:
                stream = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)
                raise
            with stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_lock()
            os.replace(temporary, "journal.json", src_dir_fd=self._dir_fd, dst_dir_fd=self._dir_fd)
            temporary = None
            os.fsync(self._dir_fd)
            self._check_lock()
        except BaseException as exc:
            # A failure after replace may have published the new record. Require
            # a fresh claim and read before making any further decision.
            self._poisoned = True
            if isinstance(exc, RecoveryJournalError) or not isinstance(exc, Exception):
                raise
            raise RecoveryJournalError("MCP recovery journal could not be saved") from None
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary, dir_fd=self._dir_fd)
                except OSError:
                    pass
        self._records = records

    def scope_identity(self) -> str:
        """Identify the claimed directory without exposing its path."""
        with self._guard:
            self._check_lock()
            assert self._dir_fd is not None
            info = os.fstat(self._dir_fd)
            return f"{info.st_dev}:{info.st_ino}"

    def snapshot(self) -> list[dict[str, Any]]:
        with self._guard:
            self._check_lock()
            try:
                if self._read() != self._records:
                    raise RecoveryJournalError("MCP recovery journal changed unexpectedly")
            except Exception:
                self._poisoned = True
                raise
            return copy.deepcopy(self._records)

    def reserve(self, operation_id: str, session_id: str, server_identity: str, agent_id: str,
                pid: int, started_at: float, service_identity: str) -> None:
        with self._guard:
            self._check_lock()
            records = copy.deepcopy(self._records)
            records.append({"operation_id": operation_id, "session_id": session_id, "server_identity": server_identity,
                            "agent_id": agent_id, "pid": pid, "started_at": started_at,
                            "service_identity": service_identity, "state_digest": None,
                            "daemon_settled": False, "mailbox_settled": True})
            self._write(records)

    def _update(self, operation_id: str, action: str, digest: str | None = None) -> None:
        with self._guard:
            self._check_lock()
            records = copy.deepcopy(self._records)
            record = next((item for item in records if item["operation_id"] == operation_id), None)
            if record is None:
                raise RecoveryJournalError("MCP recovery operation is unavailable")
            if action == "arm":
                if (not _digest(digest) or record["daemon_settled"]
                        or record["state_digest"] not in (None, digest)
                        or (record["state_digest"] is not None and record["mailbox_settled"])):
                    raise RecoveryJournalError("MCP recovery operation is invalid")
                record["state_digest"] = digest
                record["mailbox_settled"] = False
            elif action == "daemon":
                record["daemon_settled"] = True
            elif action == "mailbox":
                record["mailbox_settled"] = True
            elif action == "finish":
                if not record["daemon_settled"] or not record["mailbox_settled"]:
                    raise RecoveryJournalError("MCP recovery cleanup is incomplete")
                records.remove(record)
            else:
                raise RecoveryJournalError("MCP recovery operation is invalid")
            self._write(records)

    def mark_mailbox_arming(self, operation_id: str, digest: str) -> None:
        self._update(operation_id, "arm", digest)

    def confirm_daemon_settled(self, operation_id: str) -> None:
        self._update(operation_id, "daemon")

    def confirm_mailbox_settled(self, operation_id: str) -> None:
        self._update(operation_id, "mailbox")

    def finish(self, operation_id: str) -> None:
        self._update(operation_id, "finish")
