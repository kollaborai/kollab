"""Conversation logging system with intelligence features.

This module provides comprehensive JSONL logging for all conversations,
including message threading, session management, and intelligence features
that learn from user patterns and project context.
"""

import asyncio
import json
import logging
import os
import stat
import subprocess
import tempfile
import time
import tomllib
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timezone
from importlib.metadata import version as get_version
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from kollabor_ai.session_naming import generate_session_name
from kollabor_config.file_lock import locked_file, try_lock

logger = logging.getLogger(__name__)

# Bound for the one-time tighten walk over an existing conversations tree.
_TIGHTEN_ENTRY_LIMIT = 4096



def _row_metadata_value(metadata: dict, key: str):
    """Read ``key`` from a saved row, as the chat stream reads it.

    A daemon-queue admission row keeps its request id inside ``queue_handoff``
    only; the chat stream already treats that as the row's request id (#1451).
    """
    if key == "request_id" and "request_id" not in metadata:
        handoff = metadata.get("queue_handoff")
        if isinstance(handoff, dict):
            return handoff.get("request_id")
    return metadata.get(key)

class ConversationAppendRejected(RuntimeError):
    """A synchronous admission callback rejected a new durable row."""


class ConversationAppendConflict(RuntimeError):
    """A queue request already has a row and must not be submitted again."""


class ConversationAppendUncertain(RuntimeError):
    """A committed admission could not be paired or rolled back conclusively."""


def _session_file_write_lock_path(session_file: Path) -> Path:
    """Return the stable hidden lock path shared by JSONL writers."""
    path = Path(session_file)
    return path.with_name(f".{path.name}.write.lock")


def _session_file_rewrite_lock_path(session_file: Path) -> Path:
    """Return the stable hidden lock path for rewrites and full snapshots.

    These lock files must not be unlinked while a session may still have writers:
    waiters need to open the same inode even while the JSONL is atomically replaced.
    """
    path = Path(session_file)
    return path.with_name(f".{path.name}.rewrite.lock")


@asynccontextmanager
async def _async_session_file_lock(lock_path: Path):
    """Acquire a cross-process lock without blocking the event loop while waiting."""
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(
        lock_path,
        os.O_CREAT
        | os.O_RDWR
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        while not try_lock(fd):
            await asyncio.sleep(0.05)
        yield
    finally:
        os.close(fd)


def utc_stamp(moment: Optional[datetime] = None) -> str:
    """Return a UTC ISO-8601 stamp ending in "Z" (never "+00:00").

    A naive ``moment`` is read as local wall-clock time, matching the
    values this logger recorded before stamps became true UTC.
    """
    if moment is None:
        moment = datetime.now(timezone.utc)
    elif moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _acp_display_metadata(value: Any) -> Dict[str, Any]:
    """Keep harness cards and replay updates separate from native model calls."""
    if not isinstance(value, dict) or value.get("provider") != "acp":
        return {}
    result: Dict[str, Any] = {"provider": "acp"}
    for key in (
        "request_id",
        "turn_id",
        "acp_turn_key",
        "dispatch_epoch",
        "dispatch_order",
    ):
        value_for_key = value.get(key)
        if key in {"request_id", "acp_turn_key", "dispatch_epoch"}:
            if isinstance(value_for_key, str) and value_for_key:
                result[key] = value_for_key
        elif isinstance(value_for_key, int) and not isinstance(value_for_key, bool):
            if value_for_key > 0:
                result[key] = value_for_key
    for key in ("acp_updates", "tool_calls"):
        if isinstance(value.get(key), list):
            result[key] = deepcopy([entry for entry in value[key] if isinstance(entry, dict)])
    if isinstance(value.get("stop_reason"), str):
        result["stop_reason"] = value["stop_reason"]
    return result


def _get_app_version() -> str:
    """Get application version dynamically.

    Tries package metadata first (installed version),
    then falls back to pyproject.toml (development mode).

    Returns:
        Version string or "unknown" if cannot be determined.
    """
    try:
        # Try package metadata (installed version)
        return str(get_version("kollabor"))
    except Exception:
        # Fallback to pyproject.toml (development)
        try:
            pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
            with open(pyproject_path, "rb") as f:
                pyproject = tomllib.load(f)
                return str(pyproject["project"]["version"])
        except Exception:
            return "unknown"


class KollaborConversationLogger:
    """Conversation logger with intelligence features.

    Logs every terminal interaction as structured JSON objects with
    conversation threading, user context analysis, and learning capabilities.
    """

    def __init__(self, conversations_dir: Path):
        """Initialize the conversation logger.

        Args:
            conversations_dir: Directory to store conversation JSONL files
        """
        self.conversations_dir = conversations_dir
        self.conversations_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Raw API response logs live beside the transcripts and are just as
        # private (full request/response bodies).
        self.raw_dir = self.conversations_dir / "raw"
        self.raw_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

        # Session management - use memorable session names
        self.session_id = generate_session_name()
        self.session_file = self.conversations_dir / f"{self.session_id}.jsonl"

        # Conversation state
        self.conversation_start_time = datetime.now()
        self.message_count = 0
        self.current_thread_uuid = None
        # A talk-over's cut rewrites the log off the event loop (rewrite_voice_turn):
        # appends wait for it and thread past the records it dropped.
        self._write_lock = asyncio.Lock()
        self._reparent: Dict[str, Any] = {}  # a dropped record's uuid: its parent's
        self._reparent_seen: Optional[tuple[int, int]] = None  # sidecar (mtime, size) last read

        # Memory directory (used by _load/_save_conversation_memory)
        self.memory_dir = self.conversations_dir / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._tighten_private_modes()
        self._load_conversation_memory()

        # Intelligence features
        self.user_patterns: List[str] = []
        self.project_context: Dict[str, Any] = {}
        self.conversation_themes: List[str] = []
        self.solution_history: List[Dict[str, Any]] = []

        # Dynamic context (set by llm_service before log_conversation_start)
        self.app_version = "unknown"
        self.active_plugins: List[str] = []
        self.file_interactions: Dict[str, Any] = {}
        self.llm_provider = "unknown"  # Provider type (openai, anthropic, azure_openai)

    def _tighten_private_modes(self) -> None:
        """Tighten an existing conversations tree left loose by older versions.

        Transcripts contain everything typed and every tool result, so the
        dirs are 0700 and the files 0600. mkdir(mode=...) never fixes what
        already exists, hence this bounded one-time walk at logger init.
        """
        if os.name == "nt":
            # No uid or mode bits there; the transcripts sit under the user's
            # profile folder, whose ACL keeps other users out (#268).
            return
        directories = (self.conversations_dir, self.raw_dir, self.memory_dir)
        for directory in directories:
            try:
                info = directory.lstat()
                if info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) & 0o077:
                    os.chmod(directory, 0o700)
            except OSError:
                continue
        try:
            children = sorted(
                (child for directory in directories for child in directory.iterdir()),
                key=lambda child: (not child.name.endswith(".jsonl"), str(child)),
            )
            for entries, child in enumerate(children, start=1):
                if entries > _TIGHTEN_ENTRY_LIMIT:
                    return
                try:
                    info = child.lstat()
                except OSError:
                    continue
                if info.st_uid != os.getuid():
                    continue
                if stat.S_ISDIR(info.st_mode):
                    if stat.S_IMODE(info.st_mode) & 0o077:
                        os.chmod(child, 0o700)
                elif stat.S_ISREG(info.st_mode):
                    if stat.S_IMODE(info.st_mode) & 0o077:
                        os.chmod(child, 0o600)
        except OSError:
            pass

    def record_file_interaction(self, file_path: str, operation: str) -> None:
        """Record a file interaction for session tracking.

        Called by the queue processor after successful file operations.
        Populates file_interactions so conversation_end includes
        files_modified.

        Args:
            file_path: Normalized path of the file.
            operation: Tool type (file_edit, file_create, file_delete, etc.).
        """
        self.file_interactions[file_path] = {
            "operation": operation,
            "timestamp": datetime.now().isoformat(),
        }

        logger.debug(f"File interaction recorded: {operation} {file_path}")

    async def initialize(self) -> bool:
        """Initialize async resources for conversation logger."""
        # Any async initialization can happen here
        logger.debug("Conversation logger async initialization complete")
        return True

    def reset_session(self, new_session_id: str) -> None:
        """Reset logger state for a new session.

        Encapsulates all internal state changes needed when starting
        a fresh session. Used by SessionManager during session restart.

        Args:
            new_session_id: The new session identifier
        """
        self.session_id = new_session_id
        self.session_file = self.conversations_dir / f"{new_session_id}.jsonl"
        self._reparent = {}
        self._reparent_seen = None
        self.message_count = 0
        self.conversation_start_time = datetime.now()
        self.current_thread_uuid = None
        logger.info(f"Logger reset for new session: {new_session_id}")

    def set_context(self, app_version: str, active_plugins: list) -> None:
        """Set dynamic context for session logging.

        Called before log_conversation_start() to provide runtime
        context that isn't available at logger construction time.

        Args:
            app_version: Application version string
            active_plugins: List of active plugin names
        """
        self.app_version = app_version
        self.active_plugins = active_plugins

    def set_provider(self, provider: str):
        """Update the active LLM provider.

        Args:
            provider: The provider type (e.g., "openai", "anthropic", "azure_openai", "custom")
        """
        self.llm_provider = provider
        logger.debug(f"Updated LLM provider to: {provider}")

    async def shutdown(self):
        """Shutdown conversation logger and save state."""
        # Save any pending data
        self._save_conversation_memory()
        logger.info("Conversation logger shutdown complete")

    def _load_conversation_memory(self):
        """Load conversation memory from previous sessions."""
        try:
            # Load user patterns
            patterns_file = self.memory_dir / "user_patterns.json"
            if patterns_file.exists():
                with open(patterns_file, "r") as f:
                    self.user_patterns = json.load(f)

            # Load project context
            context_file = self.memory_dir / "project_context.json"
            if context_file.exists():
                with open(context_file, "r") as f:
                    self.project_context = json.load(f)

            # Load solution history
            solutions_file = self.memory_dir / "solution_history.json"
            if solutions_file.exists():
                with open(solutions_file, "r") as f:
                    self.solution_history = json.load(f)
            else:
                self.solution_history = []

            logger.info("Loaded conversation memory from previous sessions")

        except Exception as e:
            logger.warning(f"Failed to load conversation memory: {e}")
            self.solution_history = []

    def _save_conversation_memory(self):
        """Save conversation memory for future sessions."""
        try:
            # Save user patterns
            patterns_file = self.memory_dir / "user_patterns.json"
            with open(patterns_file, "w") as f:
                json.dump(self.user_patterns, f, indent=2)

            # Save project context
            context_file = self.memory_dir / "project_context.json"
            with open(context_file, "w") as f:
                json.dump(self.project_context, f, indent=2)

            # Save solution history
            solutions_file = self.memory_dir / "solution_history.json"
            with open(solutions_file, "w") as f:
                json.dump(self.solution_history, f, indent=2)

            logger.debug("Saved conversation memory for future sessions")

        except Exception as e:
            logger.error(f"Failed to save conversation memory: {e}")

    def _get_git_branch(self) -> str:
        """Get current git branch."""
        try:
            result = subprocess.run(
                ["git", "branch", "--show-current"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return "unknown"

    def _get_working_directory(self) -> str:
        """Get current working directory."""
        return str(Path.cwd())

    def _reparent_path(self, session_file: Optional[Path] = None) -> Path:
        """Where cuts of a session file are shared with its other writers.

        Named so that no session glob (`session_*.json[l]`, `<id>*.jsonl`) matches it.
        """
        target = self.session_file if session_file is None else session_file
        return Path(target).with_suffix(".reparent")

    def _reparent_lock_path(self, session_file: Optional[Path] = None) -> Path:
        """Stable lock path for a sidecar that is replaced atomically."""
        path = self._reparent_path(session_file)
        return path.with_name(f".{path.name}.lock")

    def _read_reparent(self, session_file: Optional[Path] = None) -> Dict[str, Any]:
        """Read the parent cuts for the selected session file.

        The current session caches its map until the sidecar changes. An explicit
        historical-session append reads that file's sidecar without replacing the
        current session's in-memory map.
        """
        target = Path(self.session_file if session_file is None else session_file)
        path = self._reparent_path(target)
        if target != Path(self.session_file):
            try:
                with locked_file(self._reparent_lock_path(target), "a+", private=True):
                    with locked_file(path, "r", private=True) as f:
                        shared = json.load(f)
            except (OSError, ValueError):
                return {}
            return shared if isinstance(shared, dict) else {}

        try:
            with locked_file(self._reparent_lock_path(target), "a+", private=True):
                try:
                    info = path.stat()
                    signature = (info.st_mtime_ns, info.st_size)
                    if signature == self._reparent_seen:
                        return self._reparent
                    with locked_file(path, "r", private=True) as f:
                        shared = json.load(f)
                except (OSError, ValueError):
                    return self._reparent  # none yet, or unreadable: retry next append
        except OSError:
            return self._reparent
        if isinstance(shared, dict):
            self._reparent = shared
            self._reparent_seen = signature
        return self._reparent

    def _edit_reparent(self, session_file: Path, add: Dict[str, Any], remove: Any = ()) -> None:
        """Atomically add cuts to the shared file, or take some back.

        A stable sibling lock coordinates readers and writers across the atomic
        replacement. Invalid sidecar data is left untouched rather than replaced
        with an empty map during a rollback.
        """
        path = self._reparent_path(session_file)
        with locked_file(self._reparent_lock_path(session_file), "a+", private=True):
            try:
                with locked_file(path, "r", private=True) as f:
                    shared = json.load(f)
            except FileNotFoundError:
                shared = {}
            except json.JSONDecodeError as e:
                raise ValueError(f"invalid JSON in parent-rewrite sidecar {path}") from e
            if not isinstance(shared, dict):
                raise ValueError(f"parent-rewrite sidecar must contain a JSON object: {path}")

            shared = {k: v for k, v in {**shared, **add}.items() if k not in remove}
            serialized = json.dumps(shared)
            descriptor, temporary = tempfile.mkstemp(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
            )
            try:
                os.close(descriptor)
                with locked_file(temporary, "w", private=True) as f:
                    written = f.write(serialized)
                    if written != len(serialized):
                        raise OSError(
                            f"short write updating parent-rewrite sidecar {path}: "
                            f"wrote {written} of {len(serialized)} characters"
                        )
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temporary, path)
            except BaseException:
                try:
                    os.unlink(temporary)
                except OSError as cleanup_error:
                    logger.warning(
                        "failed to remove temporary parent-rewrite sidecar %s: %s",
                        temporary,
                        cleanup_error,
                    )
                raise

    async def _append_to_jsonl(
        self,
        message: Dict[str, Any],
        session_id: Optional[str] = None,
        *,
        idempotency_request_id: str | None = None,
        queue_transaction: dict[str, Any] | None = None,
    ) -> str | None:
        """Append to the current or explicitly named conversation JSONL.

        Raises when the record is not on disk, and counts nothing then. A failed
        attempt is truncated back to where it started, so a retry cannot duplicate
        the record and the next append never lands on a half-written line.
        """
        own = session_id is None or session_id == self.session_id
        path = (
            self.session_file
            if own
            else self.conversations_dir / f"{session_id}.jsonl"
        )
        # Bind current-session rows to the session their caller captured (the
        # row's sessionId was stamped from self.session_id at call time).
        # reset_session takes no lock and rewrite_voice_turn holds the lock
        # across a to_thread, so an append queued behind a rewrite can wake
        # up after the session was replaced: opening whatever session_file
        # points at THEN would write the old-session row into the new
        # session's file. Validate inside the lock, before opening anything.
        # Explicit old-session ACP results instead use the path selected from
        # their session_id above.
        bound_file = self.session_file

        def append_locked() -> str | None:
            # reset_session may replace the current binding while we wait on
            # either lock. Do not let the captured row land in a new session.
            if own and self.session_file != bound_file:
                logger.warning(
                    "dropped a %s JSONL append: session replaced while the "
                    "append waited on the write lock (%s)",
                    message.get("type"),
                    bound_file.name,
                )
                raise OSError(
                    "conversation record not written: session replaced while "
                    f"the append waited ({bound_file.name})"
                )

            if idempotency_request_id is not None:
                try:
                    existing = self._find_queue_user_row_unlocked(
                        path, idempotency_request_id
                    )
                except Exception as exc:
                    if queue_transaction is None:
                        raise
                    status = queue_transaction.get("status")
                    if isinstance(status, dict):
                        status.update(row_preexisting=True, row_conflict=True)
                    raise ConversationAppendConflict(
                        "queue request has ambiguous durable history"
                    ) from exc
                if existing is not None:
                    existing_uuid = existing.get("uuid")
                    status = (
                        queue_transaction.get("status")
                        if queue_transaction is not None
                        else None
                    )
                    if isinstance(status, dict):
                        status.update(row_preexisting=True, row_uuid=existing_uuid)
                    expected_message = message.get("message")
                    existing_message = existing.get("message")
                    expected_metadata = (
                        expected_message.get("metadata")
                        if isinstance(expected_message, dict)
                        else None
                    )
                    existing_metadata = (
                        existing_message.get("metadata")
                        if isinstance(existing_message, dict)
                        else None
                    )
                    if (
                        not isinstance(expected_message, dict)
                        or not isinstance(existing_message, dict)
                        or expected_message.get("content")
                        != existing_message.get("content")
                        or not isinstance(expected_metadata, dict)
                        or not isinstance(existing_metadata, dict)
                        or not isinstance(existing_uuid, str)
                        or not existing_uuid
                    ):
                        raise ValueError(
                            "queue history request conflicts with its durable row"
                        )

                    expected_handoff = expected_metadata.get("queue_handoff")
                    existing_handoff = existing_metadata.get("queue_handoff")
                    if queue_transaction is not None:
                        stable_keys = (
                            "version",
                            "conversation_uid",
                            "conversation_revision",
                            "request_id",
                            "source_attachment_refs",
                        )
                        if (
                            not isinstance(expected_handoff, dict)
                            or not isinstance(existing_handoff, dict)
                            or any(
                                expected_handoff.get(key) != existing_handoff.get(key)
                                for key in stable_keys
                            )
                        ):
                            raise ValueError(
                                "queue history request conflicts with its durable row"
                            )
                        raise ConversationAppendConflict(
                            "queue request already has a durable user row"
                        )
                    if expected_handoff != existing_handoff:
                        raise ValueError(
                            "queue history request conflicts with its durable row"
                        )
                    return existing_uuid

            reparent = self._read_reparent(path)
            parent = message.get("parentUuid")
            seen = set()
            while parent in reparent and parent not in seen:
                seen.add(parent)
                parent = reparent[parent]
            if "parentUuid" in message:
                message["parentUuid"] = parent

            row_uuid = message.get("uuid")
            if queue_transaction is not None and (
                not isinstance(row_uuid, str) or not row_uuid
            ):
                raise ValueError("conversation record has no durable ID")
            if queue_transaction is not None:
                status = queue_transaction.get("status")
                if isinstance(status, dict):
                    status.update(row_preexisting=False, row_uuid=row_uuid)
                prepare = queue_transaction.get("prepare")
                if not callable(prepare):
                    raise TypeError("queue history transaction is invalid")
                if prepare(row_uuid, message) is not True:
                    raise ConversationAppendRejected(
                        "provider queue rejected the admission before history"
                    )

            fd: int | None = None
            start: int | None = None
            committed = queue_transaction is not None
            write_complete = False

            def rollback_admission() -> bool:
                if not committed:
                    return True
                rollback = queue_transaction.get("rollback")
                if not callable(rollback):
                    return False
                try:
                    return rollback(row_uuid, message) is True
                except BaseException:
                    logger.exception("queue admission rollback failed")
                    return False

            try:
                data = memoryview((json.dumps(message) + "\n").encode())
                fd = os.open(
                    path,
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                    0o600,
                )
                start = os.fstat(fd).st_size
                while data:
                    written = os.write(fd, data)
                    if written <= 0:
                        raise OSError("JSONL write made no progress")
                    data = data[written:]
                write_complete = True

                if queue_transaction is not None:
                    os.fsync(fd)
                    finalize = queue_transaction.get("finalize")
                    if not callable(finalize):
                        raise TypeError("queue history transaction is invalid")
                    finalize(row_uuid, message)
            except BaseException as error:
                if fd is not None and start is not None and not write_complete:
                    try:
                        os.ftruncate(fd, start)
                    except OSError:
                        logger.exception("failed to truncate a partial conversation row")
                rolled_back = rollback_admission()
                if fd is not None and start is not None and rolled_back:
                    try:
                        os.ftruncate(fd, start)
                        if queue_transaction is not None:
                            os.fsync(fd)
                    except OSError:
                        logger.exception("failed to remove a rejected queue history row")
                        rolled_back = False
                if write_complete and not rolled_back:
                    if own:
                        self.message_count += 1
                    status = (
                        queue_transaction.get("status")
                        if queue_transaction is not None
                        else None
                    )
                    if isinstance(status, dict):
                        status.update(row_persisted=True, append_uncertain=True)
                    raise ConversationAppendUncertain(
                        "provider custody or durable history could not be rolled back"
                    ) from error
                if committed and not rolled_back:
                    status = queue_transaction.get("status")
                    if isinstance(status, dict):
                        status["append_uncertain"] = True
                    raise ConversationAppendUncertain(
                        "provider custody could not be rolled back after a write failure"
                    ) from error
                raise
            finally:
                if fd is not None:
                    os.close(fd)

            if own:
                self.message_count += 1
            if queue_transaction is not None:
                status = queue_transaction.get("status")
                if isinstance(status, dict):
                    status["row_persisted"] = True
            return row_uuid

        async with self._write_lock:
            if queue_transaction is not None:
                # Match rewrite_voice_turn's lock order before entering the
                # short synchronous provider-commit/JSONL/media transaction.
                async with _async_session_file_lock(
                    _session_file_rewrite_lock_path(path)
                ):
                    async with _async_session_file_lock(
                        _session_file_write_lock_path(path)
                    ):
                        return append_locked()
            async with _async_session_file_lock(_session_file_write_lock_path(path)):
                return append_locked()

    @staticmethod
    def _find_queue_user_row_unlocked(
        path: Path, request_id: str
    ) -> Dict[str, Any] | None:
        """Find the one durable user row for a queue request while file-locked."""
        if not path.exists():
            return None
        found = None
        with open(path, "r", encoding="utf-8") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict) or row.get("type") != "user":
                    continue
                message = row.get("message")
                metadata = message.get("metadata") if isinstance(message, dict) else None
                handoff = metadata.get("queue_handoff") if isinstance(metadata, dict) else None
                if not isinstance(handoff, dict) or handoff.get("request_id") != request_id:
                    continue
                if found is not None:
                    raise ValueError("queue request has duplicate durable rows")
                found = row
        return found

    def _analyze_user_context(self, content: str) -> Dict[str, Any]:
        """Analyze user context from message content."""
        context: Dict[str, Any] = {
            "message_length": len(content),
            "has_code": "```" in content,
            "has_question": "?" in content,
            "has_command": any(
                cmd in content.lower()
                for cmd in ["fix", "create", "update", "delete", "implement"]
            ),
            "detected_intent": self._detect_intent(content),
        }

        # Learn from patterns (deduplicated)
        new_patterns = []
        if context["has_command"]:
            new_patterns.append("prefers_direct_commands")
        if context["message_length"] > 200:
            new_patterns.append("provides_detailed_context")
        if context["has_code"]:
            new_patterns.append("shares_code_frequently")
        if context["has_question"]:
            new_patterns.append("asks_clarifying_questions")

        # Add new patterns (deduplicated)
        for pattern in new_patterns:
            if pattern not in self.user_patterns:
                self.user_patterns.append(pattern)
                logger.debug(f"Learned user pattern: {pattern}")

        # Update project context based on content
        self._update_project_context(content)

        return context

    def _update_project_context(self, content: str):
        """Update project context based on message content."""
        # Track file mentions
        import re

        file_mentions = re.findall(
            r"(?:core/|plugins/|tests/|\.py|\.json|\.md)\S*", content
        )
        for file_path in file_mentions:
            if file_path not in self.project_context:
                self.project_context[file_path] = {
                    "mentions": 0,
                    "first_mentioned": datetime.now().isoformat(),
                    "context": "user_discussion",
                }
            self.project_context[file_path]["mentions"] += 1
            self.project_context[file_path][
                "last_mentioned"
            ] = datetime.now().isoformat()

        # Track technologies mentioned
        technologies = [
            "python",
            "async",
            "json",
            "mcp",
            "terminal",
            "llm",
            "hook",
            "plugin",
        ]
        mentioned_tech = [tech for tech in technologies if tech in content.lower()]
        if mentioned_tech:
            if "technologies" not in self.project_context:
                self.project_context["technologies"] = {}
            for tech in mentioned_tech:
                if tech not in self.project_context["technologies"]:
                    self.project_context["technologies"][tech] = 0
                self.project_context["technologies"][tech] += 1

    def _analyze_assistant_response(self, content: str):
        """Analyze assistant response to learn solution patterns."""
        # Track successful solution patterns
        solution_patterns = []

        if "<terminal>" in content:
            solution_patterns.append("uses_terminal_commands")
        if "<tool" in content:
            solution_patterns.append("uses_mcp_tools")
        if "```" in content:
            solution_patterns.append("provides_code_examples")
        if len(content) > 500:
            solution_patterns.append("provides_detailed_explanations")
        if any(
            word in content.lower()
            for word in ["because", "therefore", "however", "first", "next", "then"]
        ):
            solution_patterns.append("explains_reasoning")

        # Add to solution history
        if solution_patterns:
            solution_entry = {
                "timestamp": datetime.now().isoformat(),
                "patterns": solution_patterns,
                "content_length": len(content),
                "session_id": self.session_id,
            }
            self.solution_history.append(solution_entry)

            # Keep only last 100 solutions
            if len(self.solution_history) > 100:
                self.solution_history = self.solution_history[-100:]

    def _detect_intent(self, content: str) -> str:
        """Detect user intent from message."""
        content_lower = content.lower()

        if any(word in content_lower for word in ["fix", "bug", "error", "broken"]):
            return "debugging"
        elif any(
            word in content_lower for word in ["create", "new", "add", "implement"]
        ):
            return "feature_development"
        elif any(
            word in content_lower
            for word in ["refactor", "clean", "improve", "optimize"]
        ):
            return "refactoring"
        elif any(word in content_lower for word in ["help", "how", "what", "explain"]):
            return "seeking_help"
        elif any(word in content_lower for word in ["test", "check", "verify"]):
            return "testing"
        else:
            return "general_conversation"

    def _get_session_context(self) -> Dict[str, Any]:
        """Get current session context."""
        return {
            "conversation_phase": self._determine_conversation_phase(),
            "message_count": self.message_count,
            "session_duration": (
                datetime.now() - self.conversation_start_time
            ).total_seconds(),
            "recurring_themes": (
                list(set(self.conversation_themes[-10:]))
                if self.conversation_themes
                else []
            ),
            "active_files": (
                list(self.file_interactions.keys())[-5:]
                if self.file_interactions
                else []
            ),
        }

    def _determine_conversation_phase(self) -> str:
        """Determine current phase of conversation."""
        if self.message_count < 2:
            return "initiation"
        elif self.message_count < 10:
            return "exploration"
        elif self.message_count < 30:
            return "development"
        else:
            return "deep_work"

    def _get_project_awareness(self) -> Dict[str, Any]:
        """Get project awareness context."""
        return {
            "project_type": self.project_context.get("type", "python_terminal_app"),
            "architecture": self.project_context.get("architecture", "plugin_based"),
            "recent_changes": self.project_context.get("recent_changes", []),
            "known_issues": self.project_context.get("known_issues", []),
            "coding_standards": self.project_context.get("coding_standards", {}),
        }

    def _get_related_sessions(self) -> List[str]:
        """Find related previous sessions."""
        related = []
        try:
            # Look for sessions with similar themes
            for session_file in self.conversations_dir.glob("session_*.jsonl"):
                if session_file.name != self.session_file.name:
                    # Simple heuristic: sessions from same day
                    if session_file.name[:10] == self.session_file.name[:10]:
                        related.append(session_file.stem)
                    if len(related) >= 3:
                        break
        except Exception as e:
            logger.warning(f"Failed to find related sessions: {e}")
        return related

    async def log_conversation_start(self):
        """Log conversation root structure with metadata."""
        root_message = {
            "type": "conversation_metadata",
            "sessionId": self.session_id,
            "startTime": utc_stamp(self.conversation_start_time),
            "endTime": None,
            "uuid": str(uuid4()),
            "timestamp": utc_stamp(),
            "cwd": self._get_working_directory(),
            "gitBranch": self._get_git_branch(),
            "version": (
                self.app_version
                if self.app_version != "unknown"
                else _get_app_version()
            ),
            "provider": self.llm_provider,
            "conversation_context": {
                "active_plugins": self.active_plugins,
                "session_goals": [],
                "conversation_summary": "",
            },
            "kollabor_intelligence": {
                "conversation_memory": {
                    "related_sessions": self._get_related_sessions(),
                    "recurring_themes": [],
                    "user_patterns": (
                        self.user_patterns[:10] if self.user_patterns else []
                    ),
                }
            },
        }

        await self._append_to_jsonl(root_message)
        logger.info(
            f"Logged conversation start: {self.session_id} (provider={self.llm_provider})"
        )

    async def log_user_message(
        self,
        content: str,
        parent_uuid: Optional[str] = None,
        user_context: Optional[Dict] = None,
        *,
        message_metadata: Optional[Dict[str, Any]] = None,
        queue_transaction: Dict[str, Any] | None = None,
    ) -> str:
        """Log user message with intelligence features and trusted metadata."""
        message_uuid = str(uuid4())
        logged_message: Dict[str, Any] = {"role": "user", "content": content}
        if message_metadata is not None:
            if not isinstance(message_metadata, dict):
                raise TypeError("message metadata must be a mapping")
            logged_message["metadata"] = deepcopy(message_metadata)

        message: Dict[str, Any] = {
            "parentUuid": parent_uuid,
            "isSidechain": False,
            "userType": "external",
            "cwd": self._get_working_directory(),
            "sessionId": self.session_id,
            "version": (
                self.app_version
                if self.app_version != "unknown"
                else _get_app_version()
            ),
            "gitBranch": self._get_git_branch(),
            "type": "user",
            "message": logged_message,
            "uuid": message_uuid,
            "timestamp": utc_stamp(),
            "kollabor_intelligence": {
                "user_context": user_context or self._analyze_user_context(content),
                "session_context": self._get_session_context(),
                "project_awareness": self._get_project_awareness(),
            },
        }

        queue_handoff = (
            message_metadata.get("queue_handoff")
            if isinstance(message_metadata, dict)
            else None
        )
        request_id = (
            queue_handoff.get("request_id")
            if isinstance(queue_handoff, dict)
            else None
        )
        persisted_uuid = await self._append_to_jsonl(
            message,
            idempotency_request_id=(
                request_id if isinstance(request_id, str) and request_id else None
            ),
            queue_transaction=queue_transaction,
        )
        if isinstance(persisted_uuid, str) and persisted_uuid:
            message_uuid = persisted_uuid

        # Update conversation themes
        intent = message["kollabor_intelligence"]["user_context"].get("detected_intent")
        if intent:
            self.conversation_themes.append(intent)

        # Save updated conversation memory
        self._save_conversation_memory()

        return message_uuid

    async def update_user_message_metadata(
        self,
        message_uuid: str,
        *,
        expected_metadata: Dict[str, Any],
        updates: Dict[str, Any],
        remove_metadata_keys: List[str] | tuple[str, ...] = (),
    ) -> bool:
        """Atomically update metadata on one exact user row in the current log.

        ACP assigns dispatch order when a prompt actually begins, after its
        admission row was written. The row UUID and expected identity prevent a
        delayed callback from modifying a reused request ID or another turn.
        ``remove_metadata_keys`` supports lifecycle transitions that retire
        private admission markers from the durable row.

        Returns False when the row is missing or does not match; raises
        ``OSError`` when the log file cannot be read or rewritten.
        """
        if (
            not isinstance(message_uuid, str)
            or not message_uuid
            or not isinstance(expected_metadata, dict)
            or not expected_metadata
            or not isinstance(updates, dict)
            or not updates
            or not isinstance(remove_metadata_keys, (list, tuple))
            or any(
                not isinstance(key, str) or not key
                for key in remove_metadata_keys
            )
            or set(remove_metadata_keys) & set(updates)
        ):
            return False
        try:
            json.dumps(updates)
        except (TypeError, ValueError):
            return False

        async with self._write_lock:
            path = Path(self.session_file)
            return await asyncio.to_thread(
                self._update_user_message_metadata_with_file_locks,
                path,
                message_uuid,
                expected_metadata,
                updates,
                tuple(remove_metadata_keys),
            )

    async def reorder_native_queue_history(
        self, rows: list[tuple[str, str]] | tuple[tuple[str, str], ...]
    ) -> bool:
        """Project exact durable queue rows in provider dispatch order.

        Queue items carry the UUID of their own durable user row separately
        from parent_uuid. Match both UUID and content before moving rows among
        their existing JSONL slots; unrelated conversation records stay put.
        """
        if (
            not isinstance(rows, (list, tuple))
            or any(
                not isinstance(row, tuple)
                or len(row) != 2
                or not isinstance(row[0], str)
                or not row[0]
                or not isinstance(row[1], str)
                for row in rows
            )
            or len({row[0] for row in rows}) != len(rows)
        ):
            return False
        if len(rows) < 2:
            return True

        async with self._write_lock:
            path = Path(self.session_file)
            return await asyncio.to_thread(
                self._reorder_native_queue_history_with_file_locks,
                path,
                tuple(rows),
            )

    def _reorder_native_queue_history_with_file_locks(
        self, path: Path, rows: tuple[tuple[str, str], ...]
    ) -> bool:
        """Reorder exact queued user rows under the shared file locks."""
        temp_path: Path | None = None
        with locked_file(_session_file_rewrite_lock_path(path), "a+", private=True):
            with locked_file(_session_file_write_lock_path(path), "a+", private=True):
                if self.session_file != path or not path.is_file():
                    return False
                try:
                    with open(path, "rb") as source:
                        original = source.readlines()
                    expected_content = dict(rows)
                    targets = set(expected_content)
                    slots: list[int] = []
                    rows_by_uuid: dict[str, bytes] = {}
                    for index, raw_line in enumerate(original):
                        try:
                            record = json.loads(raw_line)
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        if not isinstance(record, dict):
                            continue
                        row_uuid = record.get("uuid")
                        if not isinstance(row_uuid, str) or row_uuid not in targets:
                            continue
                        if record.get("type") != "user":
                            continue
                        message = record.get("message")
                        if (
                            not isinstance(message, dict)
                            or message.get("content") != expected_content[row_uuid]
                        ):
                            continue
                        if row_uuid in rows_by_uuid:
                            return False
                        rows_by_uuid[row_uuid] = raw_line
                        slots.append(index)

                    # A concurrently admitted item may not have finished its
                    # durable append yet. Reorder the exact rows that exist;
                    # its later append will reconcile the queue again.
                    ordered = [
                        row_uuid
                        for row_uuid, _content in rows
                        if row_uuid in rows_by_uuid
                    ]
                    if len(ordered) < 2:
                        return True
                    output = list(original)
                    for index, row_uuid in zip(slots, ordered):
                        output[index] = rows_by_uuid[row_uuid]
                    if output == original:
                        return True

                    fd, temp_name = tempfile.mkstemp(
                        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
                    )
                    temp_path = Path(temp_name)
                    try:
                        with os.fdopen(fd, "wb") as target:
                            target.writelines(output)
                            target.flush()
                            os.fsync(target.fileno())
                        if self.session_file != path:
                            return False
                        os.replace(temp_path, path)
                        temp_path = None
                        directory_fd = os.open(path.parent, os.O_RDONLY)
                        try:
                            os.fsync(directory_fd)
                        finally:
                            os.close(directory_fd)
                    finally:
                        if temp_path is not None:
                            temp_path.unlink(missing_ok=True)
                    return True
                except OSError:
                    logger.exception(
                        "failed to reconcile native queue history order in %s", path
                    )
                    return False

    def _update_user_message_metadata_with_file_locks(
        self,
        path: Path,
        message_uuid: str,
        expected_metadata: Dict[str, Any],
        updates: Dict[str, Any],
        remove_metadata_keys: tuple[str, ...],
    ) -> bool:
        """Rewrite one exact JSONL row under the shared rewrite/write locks."""
        temp_path: Path | None = None
        with locked_file(_session_file_rewrite_lock_path(path), "a+", private=True):
            with locked_file(_session_file_write_lock_path(path), "a+", private=True):
                if self.session_file != path or not path.is_file():
                    return False
                output: list[bytes] = []
                found = False
                changed = False
                try:
                    with open(path, "rb") as source:
                        for raw_line in source:
                            try:
                                record = json.loads(raw_line)
                            except (UnicodeDecodeError, json.JSONDecodeError):
                                output.append(raw_line)
                                continue
                            if (
                                not isinstance(record, dict)
                                or record.get("uuid") != message_uuid
                                or record.get("type") != "user"
                            ):
                                output.append(raw_line)
                                continue
                            if found:
                                return False
                            found = True
                            message = record.get("message")
                            metadata = (
                                message.get("metadata")
                                if isinstance(message, dict)
                                else None
                            )
                            if not isinstance(metadata, dict) or any(
                                _row_metadata_value(metadata, key) != value
                                for key, value in expected_metadata.items()
                            ):
                                return False
                            if any(
                                key in metadata and metadata[key] != value
                                for key, value in updates.items()
                            ):
                                return False
                            changed = any(
                                metadata.get(key) != value
                                for key, value in updates.items()
                            ) or any(key in metadata for key in remove_metadata_keys)
                            metadata.update(deepcopy(updates))
                            for key in remove_metadata_keys:
                                metadata.pop(key, None)
                            output.append((json.dumps(record) + "\n").encode())
                    if not found:
                        return False
                    if not changed:
                        return True

                    fd, temp_name = tempfile.mkstemp(
                        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
                    )
                    temp_path = Path(temp_name)
                    try:
                        with os.fdopen(fd, "wb") as target:
                            for part in output:
                                target.write(part)
                            target.flush()
                            os.fsync(target.fileno())
                        if self.session_file != path:
                            return False
                        os.replace(temp_path, path)
                        temp_path = None
                        directory_fd = os.open(path.parent, os.O_RDONLY)
                        try:
                            os.fsync(directory_fd)
                        finally:
                            os.close(directory_fd)
                    finally:
                        if temp_path is not None:
                            temp_path.unlink(missing_ok=True)
                    return True
                except OSError:
                    # A failed write is not a row mismatch: callers retry or
                    # report it, so it must not be folded into False.
                    logger.exception("failed to update user metadata in %s", path)
                    raise

    async def log_assistant_message(
        self,
        content: str,
        parent_uuid: str,
        usage_stats: Optional[Dict] = None,
        model: Optional[str] = None,
        thinking_content: Optional[List[str]] = None,
        tool_calls: Optional[List[Dict]] = None,
        provider_reasoning: Optional[Dict[str, Any]] = None,
        display_content: Optional[str] = None,
        turn_id: Optional[str] = None,
        display_metadata: Optional[Dict[str, Any]] = None,
        voice_turn_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> str:
        """Log assistant response with usage statistics.

        Args:
            content: Assistant response content
            parent_uuid: Parent message UUID for threading
            usage_stats: Optional token usage statistics
            model: Optional model name from API response (defaults to configured model)
            thinking_content: Optional list of thinking content blocks
            tool_calls: Optional list of tool call dicts with id, name, input keys
            provider_reasoning: Provider-native reasoning artifacts, stored
                verbatim so a resumed session can hand them back to the model
            display_content: Optional visible text for XML tool replies. An
                empty string is meaningful: an XML-only assistant response
                should not replay its raw tool tags as chat text.
            turn_id: Stable stream identity for the assistant turn, used to
                reconstruct the same transcript row identities after resume.
            display_metadata: ACP cards, updates and stop reason for replay;
                excluded from native provider tool-call reconstruction
            voice_turn_id: The voice turn a reply belongs to, so a talk-over
                can cut it here too (rewrite_voice_turn)
            session_id: The session this reply belongs to when it is not the
                logger's current one (a turn that finished after another
                conversation was resumed); its own log gets the record
        """
        message_uuid = str(uuid4())

        # Use provided model or fallback to provider or "unknown"
        actual_model = model or self.llm_provider or "unknown"

        # Build content array: text + optional tool_use items
        content_items = []
        if content:
            content_items.append({"type": "text", "text": content})
        if tool_calls:
            for tc in tool_calls:
                content_items.append(
                    {
                        "type": "tool_use",
                        "id": tc.get("id", ""),
                        "name": tc.get("name", "unknown"),
                        "input": tc.get("input", tc.get("arguments", {})),
                    }
                )
        # Fallback: always have at least one text item
        if not content_items:
            content_items.append({"type": "text", "text": ""})

        message: Dict[str, Any] = {
            "parentUuid": parent_uuid,
            "isSidechain": False,
            "userType": "external",
            "cwd": self._get_working_directory(),
            "sessionId": session_id or self.session_id,
            "version": (
                self.app_version
                if self.app_version != "unknown"
                else _get_app_version()
            ),
            "gitBranch": self._get_git_branch(),
            "provider": self.llm_provider,
            "message": {
                "id": f"msg_kollabor_{int(time.time())}",
                "type": "message",
                "role": "assistant",
                "model": actual_model,
                "content": content_items,
                "stop_reason": "tool_use" if tool_calls else None,
                "stop_sequence": None,
                "usage": usage_stats or {},
            },
            "requestId": f"req_kollabor_{int(time.time())}",
            "type": "assistant",
            "uuid": message_uuid,
            "timestamp": utc_stamp(),
        }

        # Add kollabor_intelligence only when thinking content or duration exists
        if thinking_content or (usage_stats and usage_stats.get("thinking_duration")):
            message["kollabor_intelligence"] = {
                "thinking": thinking_content or [],
                "has_thinking": bool(thinking_content),
                "thinking_duration": (
                    usage_stats.get("thinking_duration") if usage_stats else None
                ),
            }

        if provider_reasoning:
            message["provider_reasoning"] = provider_reasoning
        if display_content is not None:
            message["display_content"] = display_content
        if isinstance(turn_id, str) and turn_id:
            message["turn_id"] = turn_id
        if replay_metadata := _acp_display_metadata(display_metadata):
            message["display_metadata"] = replay_metadata
        if voice_turn_id:
            message["voice_turn_id"] = voice_turn_id

        await self._append_to_jsonl(message, session_id)

        # Analyze assistant response for learning
        self._analyze_assistant_response(content)

        # Save updated conversation memory
        self._save_conversation_memory()

        return message_uuid

    async def rewrite_voice_turn(
        self, turn_id: str, count: int, edits: Dict[int, Optional[str]]
    ) -> Optional[Dict[str, Any]]:
        """Apply a talk-over's cut to a voice turn's logged replies, in place.

        The turn's replies are its assistant records with this voice_turn_id, in
        order: `count` of them, or nothing changes. `edits` maps a reply's
        position to its new text, or None to drop it (its children then thread
        under its parent). The cut runs off the event loop. A stable per-session
        rewrite lock serializes cuts and snapshots; a second stable lock protects
        append, tail-copy, and swap. Appends can run while the temporary cut is
        built, then are threaded past dropped replies inside the swap lock.
        Returns each dropped record's uuid with its parent's, None when the log
        was not cut.
        """
        async with self._write_lock:
            path = Path(self.session_file)
            dropped = await asyncio.to_thread(
                self._rewrite_voice_turn_with_file_locks,
                path,
                turn_id,
                count,
                edits,
            )
            if dropped is None:
                return None
            if path == self.session_file:
                self._reparent.update(dropped)
            return dropped

    def _rewrite_voice_turn_with_file_locks(
        self, path: Path, turn_id: str, count: int, edits: Dict[int, Optional[str]]
    ) -> Optional[Dict[str, Any]]:
        """Serialize rewrites; atomically thread the final tail past the cut."""
        with locked_file(
            _session_file_rewrite_lock_path(path), "a+", private=True
        ):
            cut = self._rewrite_voice_turn(path, turn_id, count, edits)
            if cut is None:
                return None
            dropped, temp, end = cut
            try:
                with locked_file(
                    _session_file_write_lock_path(path), "a+", private=True
                ):
                    try:
                        self._edit_reparent(path, dropped)  # new appends thread past the cut
                        with open(path, "rb") as log, open(temp, "ab") as new:
                            log.seek(end)
                            # Appends during cut construction may still hang under a
                            # reply this cut drops; rewrite their parent before swap.
                            new.write(self._thread_past(log.read(), dropped))
                        os.replace(temp, path)
                    except BaseException:
                        Path(temp).unlink(missing_ok=True)
                        try:
                            self._edit_reparent(path, {}, remove=dropped)
                        except (OSError, ValueError) as e:
                            logger.warning(
                                "voice cut not taken back from %s: %s",
                                self._reparent_path(path),
                                e,
                            )
                        raise
            except BaseException:
                # Also clean up if the stable write lock itself could not be opened.
                Path(temp).unlink(missing_ok=True)
                raise
            return dropped

    @staticmethod
    def _thread_past(tail: bytes, dropped: Dict[str, Any]) -> bytes:
        """`tail` with each row's parent walked through `dropped`; other bytes kept as written."""
        out = []
        for line in tail.splitlines(keepends=True):
            try:
                record = json.loads(line)
            except ValueError:  # includes a line still being written
                out.append(line)
                continue
            parent = record.get("parentUuid") if isinstance(record, dict) else None
            seen = set()
            while parent in dropped and parent not in seen:
                seen.add(parent)
                parent = dropped[parent]
            if isinstance(record, dict) and record.get("parentUuid") != parent:
                record["parentUuid"] = parent
                line = (json.dumps(record) + "\n").encode()
            out.append(line)
        return b"".join(out)

    def _rewrite_voice_turn(
        self, path: Path, turn_id: str, count: int, edits: Dict[int, Optional[str]]
    ) -> Optional[tuple[Dict[str, Any], str, int]]:
        """The cut log in a temp file: (dropped, the temp path, the bytes it covers)."""
        try:
            data = path.read_bytes()
        except OSError:
            return None
        end = data.rfind(b"\n") + 1  # a line still being written goes with the tail
        lines = data[:end].decode().splitlines()
        records: List[Any] = []
        for line in lines:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                records.append(line)  # kept as written
        replies = [
            record
            for record in records
            if isinstance(record, dict)
            and record.get("type") == "assistant"
            and record.get("voice_turn_id") == turn_id
        ]
        if len(replies) != count:
            logger.warning(
                "voice turn %s: %d logged replies, %d in history; log not cut",
                turn_id, len(replies), count,
            )
            return None
        dropped: Dict[str, Any] = {}  # uuid: its parent
        skip = set()
        for position, text in edits.items():
            record = replies[position]
            message = record.get("message") or {}
            calls = [
                item
                for item in message.get("content") or []
                if isinstance(item, dict) and item.get("type") == "tool_use"
            ]
            # No empty text block: providers refuse one.
            content = [{"type": "text", "text": text}] if text else []
            if text is None or not (content or calls):
                skip.add(id(record))
                if record.get("uuid"):
                    dropped[record["uuid"]] = record.get("parentUuid")
                continue
            message["content"] = [*content, *calls]
            if isinstance(record.get("display_content"), str):
                # The display projection is independently persisted for XML
                # replies. Keep it in step with a voice cut, including an
                # intentionally empty value for an XML-only reply.
                record["display_content"] = text or ""
        kept = []
        for record in records:
            if isinstance(record, dict):
                if id(record) in skip:
                    continue
                parent = record.get("parentUuid")
                while parent in dropped:
                    parent = dropped[parent]
                if "parentUuid" in record:
                    record["parentUuid"] = parent
            kept.append(record if isinstance(record, str) else json.dumps(record))
        fd, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write("".join(line + "\n" for line in kept))
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
        return dropped, temp, end

    async def log_system_message(
        self,
        content: str,
        parent_uuid: str,
        subtype: str = "informational",
        tool_use_id: Optional[str] = None,
        tool_result: Optional[Dict[str, Any]] = None,
        chat_stream_row: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Log system messages including hook outputs and tool calls."""
        message_uuid = str(uuid4())

        message: Dict[str, Any] = {
            "parentUuid": parent_uuid,
            "isSidechain": False,
            "userType": "external",
            "cwd": self._get_working_directory(),
            "sessionId": self.session_id,
            "version": (
                self.app_version
                if self.app_version != "unknown"
                else _get_app_version()
            ),
            "gitBranch": self._get_git_branch(),
            "type": "system",
            "subtype": subtype,
            "content": content,
            "isMeta": False,
            "timestamp": utc_stamp(),
            "uuid": message_uuid,
            "level": "info",
        }

        if tool_use_id:
            message["toolUseID"] = tool_use_id
        if tool_result is not None:
            # Display data travels beside the existing textual log. The
            # parent UUID and toolUseID bind it to its assistant's call.
            message["tool_result"] = tool_result
        if chat_stream_row is not None:
            if not isinstance(chat_stream_row, dict):
                raise TypeError("chat stream row must be an object")
            # This row is display-only persistence. ConversationManager reads
            # it into its separate chat_stream_rows collection, never into the
            # model-facing message history.
            message["chat_stream_row"] = deepcopy(chat_stream_row)

        await self._append_to_jsonl(message)
        return message_uuid

    async def log_conversation_end(self):
        """Log conversation end and save memory."""
        # Update the root message with end time
        # Note: In production, we'd update the first line of JSONL
        # For now, append an end marker
        end_message = {
            "type": "conversation_end",
            "sessionId": self.session_id,
            "endTime": utc_stamp(),
            "uuid": str(uuid4()),
            "timestamp": utc_stamp(),
            "summary": {
                "total_messages": self.message_count,
                "duration": (
                    datetime.now() - self.conversation_start_time
                ).total_seconds(),
                "themes": (
                    list(set(self.conversation_themes))
                    if self.conversation_themes
                    else []
                ),
                "files_modified": (
                    [
                        path
                        for path, info in self.file_interactions.items()
                        if info.get("operation")
                        not in ("file_read", "file_grep", "file_mkdir", "file_rmdir")
                    ]
                    if self.file_interactions
                    else []
                ),
            },
        }

        await self._append_to_jsonl(end_message)

        # Save conversation memory
        self._save_conversation_memory()

        logger.info(f"Logged conversation end: {self.session_id}")

    def list_sessions(
        self, filters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """List available sessions with metadata.

        Args:
            filters: Optional filters for sessions

        Returns:
            List of session metadata sorted by newest first
        """
        sessions = []

        try:
            # Find both old format (session_*) and new format (YYMMDDHHMM-*) files
            all_files = list(self.conversations_dir.glob("session_*.jsonl")) + list(
                self.conversations_dir.glob(
                    "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-*.jsonl"
                )
            )

            for session_file in all_files:
                try:
                    session_info = self._parse_session_file(session_file, filters)
                    if session_info:
                        sessions.append(session_info)
                except Exception as e:
                    logger.warning(f"Failed to parse session file {session_file}: {e}")
                    continue

            # Sort by newest first - robust sorting with multiple fallbacks
            def _sort_key(session: Dict) -> datetime:
                """Extract sortable datetime from session with fallbacks."""
                # 1. Try parsed start_time from metadata
                start_time = session.get("start_time")
                if start_time:
                    try:
                        return datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                    except (ValueError, AttributeError):
                        pass

                # 2. Try filename parsing for new format (YYMMDDHHMM-*)
                session_id = session.get("session_id", "")
                if "-" in session_id:
                    try:
                        # New format: YYMMDDHHMM-random_string
                        timestamp_str = session_id[:10]
                        return datetime.strptime(timestamp_str, "%y%m%d%H%M").replace(
                            tzinfo=timezone.utc
                        )
                    except ValueError:
                        pass

                # 3. Try filename parsing for old format (session_YYYYMMDD_HHMMSS*)
                if session_id.startswith("session_"):
                    try:
                        timestamp_str = session_id[8:19]  # Extract YYYYMMDD_HHMMSS
                        return datetime.strptime(
                            timestamp_str, "%Y%m%d_%H%M%S"
                        ).replace(tzinfo=timezone.utc)
                    except ValueError:
                        pass

                # 4. Fallback to file modification time
                try:
                    file_path = Path(session.get("file_path", ""))
                    return datetime.fromtimestamp(
                        file_path.stat().st_mtime, tz=timezone.utc
                    )
                except (OSError, AttributeError):
                    pass

                # 5. Last resort: epoch
                return datetime.min.replace(tzinfo=timezone.utc)

            sessions.sort(key=_sort_key, reverse=True)

        except Exception as e:
            logger.error(f"Failed to scan sessions directory: {e}")

        return sessions

    def _parse_session_file(
        self, session_file: Path, filters: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Parse a session file and extract metadata.

        Args:
            session_file: Path to session JSONL file
            filters: Optional filters

        Returns:
            Session metadata or None if should be filtered out
        """
        from kollabor_ai.session_parser import parse_session_jsonl

        session_info = parse_session_jsonl(session_file)
        if session_info is None:
            return None

        # Apply filters (logger-specific)
        if filters:
            if "working_directory" in filters:
                if session_info["working_directory"] != filters["working_directory"]:
                    return None
            if "git_branch" in filters:
                if session_info["git_branch"] != filters["git_branch"]:
                    return None

        return session_info

    def get_session_summary(self, session_id: str) -> Dict:
        """Get session summary for preview.

        Args:
            session_id: Session identifier

        Returns:
            Session summary
        """
        try:
            # Find session file
            session_file = None
            for file_path in self.conversations_dir.glob(f"{session_id}*.jsonl"):
                session_file = file_path
                break

            if not session_file:
                return {}

            session_info = self._parse_session_file(session_file)
            if not session_info:
                return {}

            # Extract additional summary information
            summary = {
                "metadata": session_info,
                "key_topics": session_info.get("topics", []),
                "user_patterns": [],  # TODO: Extract from memory
                "project_context": {
                    "working_directory": session_info.get("working_directory"),
                    "git_branch": session_info.get("git_branch"),
                    "files_mentioned": [],  # TODO: Extract from messages
                },
                "compatibility_score": 1.0,  # TODO: Calculate based on environment
            }

            return summary

        except Exception as e:
            logger.error(f"Failed to get session summary for {session_id}: {e}")
            return {}

    def search_sessions(self, query: str) -> List[Dict]:
        """Search sessions by content.

        Args:
            query: Search query

        Returns:
            List of matching sessions
        """
        results = []
        query_lower = query.lower()

        try:
            # Search both old format (session_*) and new format (YYMMDDHHMM-*) files
            all_files = list(self.conversations_dir.glob("session_*.jsonl")) + list(
                self.conversations_dir.glob(
                    "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-*.jsonl"
                )
            )

            for session_file in all_files:
                try:
                    # Quick filename check first
                    if query_lower in session_file.name.lower():
                        session_info = self._parse_session_file(session_file)
                        if session_info:
                            results.append(session_info)
                        continue

                    # Content search
                    with open(session_file, "r") as f:
                        content = f.read().lower()

                    if query_lower in content:
                        session_info = self._parse_session_file(session_file)
                        if session_info:
                            # Add search relevance info
                            session_info["search_relevance"] = (
                                self._calculate_search_relevance(content, query_lower)
                            )
                            results.append(session_info)

                except Exception as e:
                    logger.warning(f"Failed to search session file {session_file}: {e}")
                    continue

            # Sort by relevance (most relevant first)
            results.sort(key=lambda x: x.get("search_relevance", 0), reverse=True)

        except Exception as e:
            logger.error(f"Failed to search sessions: {e}")

        return results

    def _calculate_search_relevance(self, content: str, query: str) -> float:
        """Calculate search relevance score.

        Args:
            content: Session content
            query: Search query

        Returns:
            Relevance score (0.0 to 1.0)
        """
        # Simple relevance calculation
        query_words = query.split()
        content_words = content.split()

        if not query_words:
            return 0.0
        if not content_words:
            return 0.0

        # Count exact matches
        exact_matches = content.count(query)

        # Count word matches
        word_matches = sum(1 for word in query_words if word in content)

        # Calculate relevance based on frequency and coverage
        relevance = (exact_matches * 0.5 + word_matches * 0.1) / len(content_words)

        return min(relevance * 100, 1.0)  # Normalize to 0-1
