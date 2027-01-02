"""Task Ledger - compaction-proof task persistence.

TaskCards live on disk as JSON files. They get injected into
the system prompt on every LLM turn via the roster injection hook.
Compaction cannot touch the system prompt, so agents can never
forget their active tasks.

Lifecycle:
  enqueue -> open -> claim -> active -> (checkpoint)* -> complete/fail
      -> QA review -> closed
  assign -> active -> (checkpoint)* -> complete/fail -> QA review -> closed
  assign -> standby -> active -> (checkpoint)* -> ... (standby = no cron)
  active -> stall timeout -> requeue -> open (idle supervisor, issue #211)
  assign -> obsolete/cancelled (audited terminal state, no cron)

"open" cards are the durable koordinator work queue: unassigned work that
survives hub restarts. Any agent can claim an open card (first claim wins
under the card's advisory file lock), and the idle supervisor wakes the
coordinator whenever open work sits while the hub is idle.
"""

import json
import logging
import math
import os
import tempfile
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from kollabor_config.file_lock import lock, unlock

logger = logging.getLogger(__name__)

TERMINAL_TASK_STATUSES = frozenset(
    {"done", "failed", "closed", "cancelled", "obsolete"}
)
#: Human-readable note added when a task report is approved on receipt.
APPROVED_ON_RECEIPT = "auto-approved on receipt"
_PENDING_REPLY_FIELDS = frozenset(
    {
        "task_id",
        "assignee",
        "requested_by",
        "message_id",
        "created_at",
        "deadline_seconds",
        "status",
        "resolution",
        "terminal_status",
        "resolved_reason",
        "resolved_by_message_id",
        "resolved_at",
        "expired_at",
    }
)


@dataclass
class TaskCard:
    """A task assignment that survives context compaction."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: str = (
        "active"  # active, standby, paused, done, failed, qa_review, closed, cancelled, obsolete
    )
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    # Contract (set on creation)
    assigner: str = ""  # who assigned this
    assignee: str = ""  # who owns this
    directive: str = ""  # what to do
    deliverable: str = ""  # expected output format
    report_to: str = ""  # who gets the result
    priority: int = 5  # 1-10
    timeout_seconds: float = 0  # 0 = no timeout

    # Auto-cron (task reminder)
    cron_interval: float = 300  # remind every 5 min by default
    cron_active: bool = True  # auto-enabled on assignment
    cron_ttl_seconds: float = 7200  # auto-silence cron after 2h of no updates
    snoozed_until: float = 0  # agent asked for quiet until this timestamp

    # Progress
    checkpoints: List[Dict] = field(default_factory=list)

    # Result
    result: Optional[str] = None
    error: Optional[str] = None
    qa_reviewer: Optional[str] = None
    qa_passed: Optional[bool] = None
    qa_notes: Optional[str] = None
    qa_receipt_review_pending: bool = False
    qa_requested_at: Optional[float] = None

    # Terminalization audit
    terminal_reason: Optional[str] = None
    terminal_actor: Optional[str] = None
    terminal_message_id: Optional[str] = None
    terminalized_at: Optional[float] = None

    # Metadata
    project: str = field(default_factory=os.getcwd)

    # Idle-supervisor bookkeeping (issue #211). last_activity_at is the
    # freshness signal stall detection keys on: it is set on claim,
    # checkpoint and explicit touches, so an "active" card with no worker
    # progress for the stall threshold gets nudged, then requeued.
    last_activity_at: float = 0.0
    stall_count: int = 0
    reassignments: int = 0

    def add_checkpoint(self, note: str, data: Optional[Dict] = None):
        self.checkpoints.append(
            {
                "ts": time.time(),
                "note": note,
                "data": data or {},
            }
        )
        self.updated_at = time.time()

    def elapsed_seconds(self) -> float:
        return time.time() - self.created_at

    def elapsed_str(self) -> str:
        s = self.elapsed_seconds()
        if s < 60:
            return f"{int(s)}s"
        if s < 3600:
            return f"{int(s / 60)}m"
        return f"{int(s / 3600)}h{int((s % 3600) / 60)}m"

    def is_snoozed(self) -> bool:
        return self.snoozed_until > time.time()

    def snooze_remaining_str(self) -> str:
        left = self.snoozed_until - time.time()
        if left <= 0:
            return ""
        return f"{int(left / 60)}m" if left >= 60 else f"{int(left)}s"

    def is_timed_out(self) -> bool:
        return (
            self.timeout_seconds > 0 and self.elapsed_seconds() > self.timeout_seconds
        )

    def qa_review_expired(self) -> bool:
        """Return whether this QA card has waited past its review TTL."""
        if self.status != "qa_review" or self.cron_ttl_seconds <= 0:
            return False
        requested_at = self.qa_requested_at or self.updated_at
        return time.time() - requested_at > self.cron_ttl_seconds

    def last_checkpoint_note(self) -> str:
        if self.checkpoints:
            return str(self.checkpoints[-1].get("note", ""))
        return ""

    def summary_line(self, title_width: int = 80) -> str:
        """One compact line (id, status, priority, assigner, title) for rebirth.

        The title is the first non-empty line of the directive, truncated.
        """
        title = next(
            (
                " ".join(ln.split())
                for ln in str(self.directive or "").splitlines()
                if ln.strip()
            ),
            "",
        )
        if len(title) > title_width:
            title = title[: title_width - 3] + "..."
        return (
            f"[{self.id}] {self.status} p{self.priority} "
            f"from {self.assigner}: {title}"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "assigner": self.assigner,
            "assignee": self.assignee,
            "directive": self.directive,
            "deliverable": self.deliverable,
            "report_to": self.report_to,
            "priority": self.priority,
            "timeout_seconds": self.timeout_seconds,
            "cron_interval": self.cron_interval,
            "cron_active": self.cron_active,
            "cron_ttl_seconds": self.cron_ttl_seconds,
            "snoozed_until": self.snoozed_until,
            "checkpoints": self.checkpoints,
            "result": self.result,
            "error": self.error,
            "qa_reviewer": self.qa_reviewer,
            "qa_passed": self.qa_passed,
            "qa_notes": self.qa_notes,
            "qa_receipt_review_pending": self.qa_receipt_review_pending,
            "qa_requested_at": self.qa_requested_at,
            "terminal_reason": self.terminal_reason,
            "terminal_actor": self.terminal_actor,
            "terminal_message_id": self.terminal_message_id,
            "terminalized_at": self.terminalized_at,
            "project": self.project,
            "last_activity_at": self.last_activity_at,
            "stall_count": self.stall_count,
            "reassignments": self.reassignments,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "TaskCard":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}

        # Task cards are persisted JSON, so a hand-edited or partially
        # corrupted file can contain strings where the cron loop expects
        # numbers. Normalize those fields at the persistence boundary; one
        # malformed card must not abort the entire cron pass.
        numeric_defaults = {
            "created_at": time.time(),
            "updated_at": time.time(),
            "timeout_seconds": 0.0,
            "cron_interval": 300.0,
            "cron_ttl_seconds": 7200.0,
            "snoozed_until": 0.0,
            "qa_requested_at": None,
            "last_activity_at": 0.0,
        }
        for name, default in numeric_defaults.items():
            if name not in filtered:
                continue
            value = filtered[name]
            if value is None and default is None:
                continue
            try:
                parsed = float(value)
                if not math.isfinite(parsed):
                    raise ValueError("non-finite number")
                filtered[name] = parsed
            except (TypeError, ValueError):
                logger.warning(
                    "Normalizing malformed task field %s=%r for %s to %r",
                    name,
                    value,
                    filtered.get("id", "unknown"),
                    default,
                )
                filtered[name] = default

        return cls(**filtered)


# Stands in ``read_errors`` for the whole folder when its files cannot be listed (#912).
TASK_FOLDER = "(task folder)"


def unreadable_tasks_text(read_errors: List[str]) -> str:
    """Say what could not be read. It names no path."""
    if TASK_FOLDER in read_errors:
        return "the task folder could not be read."
    count = len(set(read_errors))
    return f"{count} task {'card' if count == 1 else 'cards'} could not be read."


class TaskLedger:
    """Manages TaskCards on disk. Survives any crash or compaction."""

    TERMINAL_STATUSES = TERMINAL_TASK_STATUSES
    EXPLICIT_TERMINAL_STATUSES = frozenset({"cancelled", "obsolete"})

    def __init__(self, tasks_dir: Optional[str] = None):
        if tasks_dir:
            self._tasks_dir = Path(tasks_dir)
        else:
            from .presence import get_hub_dir

            self._tasks_dir = get_hub_dir() / "tasks"
        self._tasks_dir.mkdir(parents=True, exist_ok=True)

    def _task_path(self, task_id: str) -> Path:
        return self._tasks_dir / f"{task_id}.json"

    def _pending_replies_path(self) -> Path:
        return self._tasks_dir / "_pending_replies.json"

    def _task_files(self, read_errors: Optional[List[str]] = None) -> List[Path]:
        """List task cards, excluding control and dispatch envelopes."""
        control_names = {
            self._pending_replies_path().name,
            self._dispatches_path().name,
        }
        try:
            names = os.listdir(self._tasks_dir)
        except FileNotFoundError:
            return []
        except OSError as e:
            logger.warning("Failed to list the tasks in %s: %s", self._tasks_dir, e)
            if read_errors is not None:
                read_errors.append(TASK_FOLDER)
            return []
        return [
            self._tasks_dir / name
            for name in names
            if name.endswith(".json") and name not in control_names
        ]

    @contextmanager
    def _file_lock(self, path: Path):
        """Hold an advisory lock beside a shared JSON file."""
        lock_path = path.with_suffix(".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        locked = False
        try:
            lock(fd)
            locked = True
            yield
        finally:
            if locked:
                unlock(fd)
            os.close(fd)

    @staticmethod
    def _load_json_object(path: Path, *, for_mutation: bool = False) -> Any:
        """Load a JSON value, optionally refusing lossy prefix recovery."""
        raw = path.read_text()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            decoder = json.JSONDecoder()
            stripped = raw.lstrip()
            value, end = decoder.raw_decode(stripped)
            if not isinstance(value, dict):
                raise
            trailing = stripped[end:]
            if trailing.strip():
                message = (
                    f"Ledger file {path.name} has non-whitespace data after its JSON "
                    "object; the original bytes were left untouched. Inspect "
                    "and repair the file before retrying this mutation."
                )
                if for_mutation:
                    raise ValueError(message)
                logger.warning(
                    "%s Returning the valid JSON prefix for reading.", message
                )
                return value
            logger.warning(
                "Recovered valid JSON object with trailing whitespace from ledger file %s",
                path.name,
            )
            return value

    @staticmethod
    def _write_json_atomic(path: Path, data: Any) -> None:
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(tmp_fd, "w") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            Path(tmp_path).unlink(missing_ok=True)
            raise

    def _read_pending_replies_unlocked(
        self, *, for_mutation: bool = False
    ) -> List[Dict[str, Any]]:
        path = self._pending_replies_path()
        if not path.exists():
            return []
        try:
            data = self._load_json_object(path, for_mutation=for_mutation)
            if isinstance(data, list):
                # Legacy pending-reply files store the reply entries at root.
                replies = data
            elif isinstance(data, dict):
                replies = data.get("expected_replies", [])
            else:
                replies = None
            if not isinstance(replies, list):
                if for_mutation:
                    raise ValueError(
                        "pending reply envelope must contain an expected_replies list"
                    )
                return []
            normalized_replies = []
            changed = False
            for item in replies:
                if not isinstance(item, dict):
                    changed = True
                    continue
                normalized = {
                    key: value
                    for key, value in item.items()
                    if key in _PENDING_REPLY_FIELDS
                }
                if len(normalized) != len(item):
                    changed = True
                normalized_replies.append(normalized)
            if changed:
                logger.warning(
                    "Normalizing malformed pending reply entries in %s", path.name
                )
                if for_mutation:
                    self._write_pending_replies_unlocked(normalized_replies)
            return normalized_replies
        except Exception as e:
            if for_mutation:
                logger.warning(
                    "Cannot safely update pending replies in %s: %s", path.name, e
                )
                raise RuntimeError(
                    "pending reply ledger is unreadable; original bytes were left "
                    "untouched"
                ) from e
            logger.debug(f"Failed to load pending replies: {e}")
            return []

    def _write_pending_replies_unlocked(self, replies: List[Dict[str, Any]]) -> None:
        self._write_json_atomic(
            self._pending_replies_path(), {"expected_replies": replies}
        )

    def _load_pending_replies(self) -> List[Dict[str, Any]]:
        with self._file_lock(self._pending_replies_path()):
            return self._read_pending_replies_unlocked()

    def _save_pending_replies(self, replies: List[Dict[str, Any]]) -> None:
        with self._file_lock(self._pending_replies_path()):
            self._write_pending_replies_unlocked(replies)

    # Dispatch records are durable coordinator state, deliberately separate from
    # the expiring expected-reply control envelope.
    DISPATCH_ACTIVE_STATUSES = frozenset(
        {"dispatching", "in_flight", "delivery_failed", "reported_unverified"}
    )
    DISPATCH_TRANSITIONS = {
        "dispatching": frozenset({"in_flight", "delivery_failed"}),
        "in_flight": frozenset({"in_flight", "delivery_failed"}),
        "delivery_failed": frozenset({"in_flight", "delivery_failed"}),
    }

    def _dispatches_path(self) -> Path:
        return self._tasks_dir / "_dispatches.json"

    def _read_dispatches_unlocked(
        self, *, for_mutation: bool = False
    ) -> List[Dict[str, Any]]:
        path = self._dispatches_path()
        if not path.exists():
            return []
        try:
            data = self._load_json_object(path, for_mutation=for_mutation)
            dispatches = data.get("dispatches", [])
            if not isinstance(dispatches, list):
                raise ValueError("dispatch envelope must contain a list")
            return dispatches
        except Exception as e:
            logger.warning("Failed to load durable hub dispatches: %s", e)
            raise RuntimeError("durable hub dispatch ledger is unreadable") from e

    def _write_dispatches_unlocked(
        self, dispatches: List[Dict[str, Any]]
    ) -> None:
        self._write_json_atomic(
            self._dispatches_path(), {"dispatches": dispatches}
        )

    def record_dispatch(
        self,
        *,
        task_id: str,
        assigned_by: str,
        assignee: str,
        directive: str,
        message_id: str,
        thread_id: str = "",
        worktree: str = "",
        commit: str = "",
    ) -> Dict[str, Any]:
        """Persist one immutable assignment; exact message_id replays are safe."""
        required = {
            "task_id": task_id,
            "assigned_by": assigned_by,
            "assignee": assignee,
            "directive": directive,
            "message_id": message_id,
        }
        if any(
            not isinstance(value, str) or not value.strip()
            for value in required.values()
        ):
            raise ValueError(
                "dispatch task, assigner, assignee, directive, and message_id "
                "are required"
            )

        message_id = message_id.strip()
        now = time.time()
        record = {
            "dispatch_id": message_id,
            "task_id": task_id.strip(),
            "assigned_by": assigned_by.strip(),
            "assignee": assignee.strip(),
            "directive": directive,
            "message_id": message_id,
            "thread_id": thread_id.strip() if isinstance(thread_id, str) else "",
            "worktree": worktree.strip() if isinstance(worktree, str) else "",
            "commit": commit.strip() if isinstance(commit, str) else "",
            "status": "dispatching",
            "created_at": now,
            "updated_at": now,
        }
        path = self._dispatches_path()
        with self._file_lock(path):
            dispatches = self._read_dispatches_unlocked(for_mutation=True)
            immutable_fields = (
                "dispatch_id",
                "task_id",
                "assigned_by",
                "assignee",
                "directive",
                "message_id",
                "thread_id",
                "worktree",
                "commit",
            )
            for existing in dispatches:
                if existing.get("message_id") != record["message_id"]:
                    continue
                if any(
                    existing.get(field) != record.get(field)
                    for field in immutable_fields
                ):
                    raise ValueError(
                        "dispatch message_id already exists with a different "
                        "immutable payload"
                    )
                return dict(existing)
            dispatches.append(record)
            self._write_dispatches_unlocked(dispatches)
        return dict(record)

    def get_dispatch(self, dispatch_id: str) -> Optional[Dict[str, Any]]:
        """Return one durable dispatch by its message/dispatch ID."""
        if not dispatch_id:
            return None
        with self._file_lock(self._dispatches_path()):
            for item in self._read_dispatches_unlocked():
                if item.get("dispatch_id", item.get("message_id")) == dispatch_id:
                    return dict(item)
        return None

    def get_dispatches_for(self, assigned_by: str) -> List[Dict[str, Any]]:
        """Return unresolved dispatches created by this coordinator identity."""
        with self._file_lock(self._dispatches_path()):
            dispatches = [
                dict(item)
                for item in self._read_dispatches_unlocked()
                if item.get("assigned_by") == assigned_by
                and item.get("status") in self.DISPATCH_ACTIVE_STATUSES
            ]
        return sorted(dispatches, key=lambda item: item.get("created_at", 0))

    def get_in_flight_dispatches_for_assignee(self, assignee: str) -> List[Dict[str, Any]]:
        """Return delivered assignments for an identity; failed or completed deliveries do not identify its work."""
        if not assignee:
            return []
        with self._file_lock(self._dispatches_path()):
            return [dict(item) for item in self._read_dispatches_unlocked()
                    if item.get("assignee") == assignee and item.get("status") == "in_flight"]

    def get_dispatches_page(
        self, assigned_by: str, *, page: int = 1, per_page: int = 10
    ) -> tuple[List[Dict[str, Any]], int]:
        """Return one page of unresolved dispatches, newest first, and the total.

        Page order matches rebirth recovery (newest first), so page 1 is the
        same set the recovery summary expands.
        """
        newest_first = list(reversed(self.get_dispatches_for(assigned_by)))
        start = (max(page, 1) - 1) * max(per_page, 1)
        return newest_first[start : start + max(per_page, 1)], len(newest_first)

    def update_dispatch(
        self,
        dispatch_id: str,
        *,
        status: str,
        delivery_error: str = "",
    ) -> bool:
        """Record a delivery result without allowing reports to be bypassed."""
        if status not in {"in_flight", "delivery_failed"}:
            raise ValueError(f"unsupported dispatch delivery status: {status}")
        path = self._dispatches_path()
        with self._file_lock(path):
            dispatches = self._read_dispatches_unlocked(for_mutation=True)
            for item in dispatches:
                if item.get("dispatch_id", item.get("message_id")) != dispatch_id:
                    continue
                current = item.get("status", "dispatching")
                if status != current and status not in self.DISPATCH_TRANSITIONS.get(
                    current, frozenset()
                ):
                    return False
                item["status"] = status
                item["updated_at"] = time.time()
                if status == "delivery_failed" and delivery_error:
                    item["delivery_error"] = delivery_error[:1000]
                elif status == "in_flight":
                    item.pop("delivery_error", None)
                self._write_dispatches_unlocked(dispatches)
                return True
        return False

    def record_dispatch_report(
        self,
        *,
        task_id: str = "",
        assignee: str,
        thread_id: str = "",
        message_id: str,
        report: str,
        worktree: str = "",
        commit: str = "",
        reply_to: str = "",
    ) -> bool:
        """Correlate completion reports with a worktree or commit evidence ref."""
        if not isinstance(report, str) or not report.strip():
            return False
        worktree = worktree.strip() if isinstance(worktree, str) else ""
        commit = commit.strip() if isinstance(commit, str) else ""
        if not worktree and not commit:
            return False
        first_line = report.strip().splitlines()[0].strip().casefold()
        if first_line != "task complete":
            return False
        if not any((task_id, thread_id, reply_to)):
            return False

        path = self._dispatches_path()
        with self._file_lock(path):
            dispatches = self._read_dispatches_unlocked(for_mutation=True)
            matches = []
            for item in dispatches:
                if item.get("assignee") != assignee:
                    continue
                if task_id and item.get("task_id") != task_id:
                    continue
                if thread_id and item.get("thread_id") != thread_id:
                    continue
                if reply_to and item.get("message_id") != reply_to:
                    continue
                if item.get("status") == "reported_unverified":
                    if item.get("report_message_id") == message_id:
                        return True
                    continue
                if item.get("status") not in {
                    "dispatching",
                    "in_flight",
                    "delivery_failed",
                }:
                    continue
                matches.append(item)

            if not matches:
                return False
            # For legacy replies with task_id only, settle the oldest matching
            # assignment first, just as expected-reply resolution does.
            item = min(matches, key=lambda entry: entry.get("created_at", 0))
            item.update(
                {
                    "status": "reported_unverified",
                    "report_message_id": message_id,
                    "report": report[:4000],
                    "reported_worktree": worktree[:2000],
                    "reported_commit": commit[:256],
                    "reported_at": time.time(),
                    "updated_at": time.time(),
                }
            )
            self._write_dispatches_unlocked(dispatches)
            return True

    def mark_dispatch_verified(
        self, dispatch_id: str, *, verified_by: str, note: str
    ) -> bool:
        """Close a report only after its original assigner records evidence."""
        if not dispatch_id or not verified_by.strip() or not note.strip():
            return False
        path = self._dispatches_path()
        with self._file_lock(path):
            dispatches = self._read_dispatches_unlocked(for_mutation=True)
            for item in dispatches:
                if item.get("dispatch_id", item.get("message_id")) != dispatch_id:
                    continue
                if item.get("assigned_by") != verified_by:
                    return False
                if item.get("status") != "reported_unverified":
                    return False
                item.update(
                    {
                        "status": "verified",
                        "verified_by": verified_by,
                        "verification_note": note.strip()[:2000],
                        "verified_at": time.time(),
                        "updated_at": time.time(),
                    }
                )
                self._write_dispatches_unlocked(dispatches)
                return True
        return False

    def _save(self, card: TaskCard) -> None:
        card.updated_at = time.time()
        self._write_card(card)

    def _save_preserve(self, card: TaskCard) -> None:
        """Save card without updating updated_at.

        Used for internal state changes (e.g. cron silencing) that
        should not reset the TTL timer.
        """
        self._write_card(card)

    def _write_card(self, card: TaskCard) -> None:
        path = self._task_path(card.id)
        with self._file_lock(path):
            self._write_json_atomic(path, card.to_dict())

    def _load(
        self,
        task_id: str,
        *,
        for_mutation: bool = False,
        read_errors: Optional[List[str]] = None,
    ) -> Optional[TaskCard]:
        path = self._task_path(task_id)
        try:
            return TaskCard.from_dict(
                self._load_json_object(path, for_mutation=for_mutation)
            )
        except FileNotFoundError:
            return None
        except Exception as e:
            logger.warning(
                "Failed to load task %s from %s%s: %s",
                task_id,
                path,
                " for mutation; original bytes were left untouched"
                if for_mutation
                else "",
                e,
            )
            if read_errors is not None:
                read_errors.append(task_id)
            return None

    def _load_mutable(
        self, task_id: str, operation: str, reviewer: str = ""
    ) -> Optional[TaskCard]:
        """Load a task only when a late operation may still mutate it.

        Terminal cards are durable acknowledgements for stale or superseded
        work. Once a card is terminal, progress, completion, QA, and snooze
        directives must not reopen it or change its audit record. The one
        exception is ``reviewer``, the agent the card reports to, deciding on
        a card whose report was approved on receipt and still awaits review.
        """
        card = self._load(task_id, for_mutation=True)
        if card is None:
            return None
        if (
            card.status == "closed"
            and card.qa_receipt_review_pending
            and card.report_to == reviewer
        ):
            return card
        if card.status in self.TERMINAL_STATUSES:
            logger.info(
                "Ignoring %s for terminal task %s (%s)",
                operation,
                card.id,
                card.status,
            )
            return None
        return card

    def create(
        self,
        assigner: str,
        assignee: str,
        directive: str,
        deliverable: str = "",
        report_to: str = "",
        priority: int = 5,
        timeout: float = 0,
        cron_interval: float = 300,
        status: str = "active",
        card_id: str = "",
    ) -> TaskCard:
        required = {
            "assigner": assigner,
            "assignee": assignee,
            "directive": directive,
        }
        missing = [name for name, value in required.items() if not str(value).strip()]
        if missing:
            raise ValueError("task assignment requires non-empty " + ", ".join(missing))

        card = TaskCard(
            id=(card_id or uuid.uuid4().hex[:8]),
            assigner=assigner,
            assignee=assignee,
            directive=directive,
            deliverable=deliverable,
            report_to=report_to or assigner,
            priority=priority,
            timeout_seconds=timeout,
            cron_interval=cron_interval,
            status=status,
            cron_active=(status != "standby"),
        )
        self._save(card)
        logger.info(
            f"Task {card.id} created: {assigner} -> {assignee}: {directive[:60]}"
        )
        return card

    def get(self, task_id: str) -> Optional[TaskCard]:
        return self._load(task_id)

    def expect_reply(
        self,
        *,
        task_id: str,
        assignee: str,
        requested_by: str,
        message_id: str,
        deadline_seconds: int,
    ) -> None:
        with self._file_lock(self._pending_replies_path()):
            replies = self._read_pending_replies_unlocked(for_mutation=True)
            # Outbound delivery can be replayed after a retry or reconnect.
            # Treat the message id as an idempotency key: a pending entry must
            # be recorded at most once, and a resolved entry must never be
            # resurrected by a replayed acknowledgement request.
            if message_id and any(
                item.get("message_id") == message_id for item in replies
            ):
                return
            replies.append(
                {
                    "task_id": task_id,
                    "assignee": assignee,
                    "requested_by": requested_by,
                    "message_id": message_id,
                    "created_at": time.time(),
                    "deadline_seconds": deadline_seconds,
                    "status": "pending",
                }
            )
            self._write_pending_replies_unlocked(replies)

    # Replies older than this are auto-expired on read.
    PENDING_REPLY_TTL = 86400  # 24 hours

    def pending_replies(self) -> List[Dict[str, Any]]:
        """Return pending replies, auto-expiring stale ones.

        Entries older than PENDING_REPLY_TTL are marked expired and
        pruned from the file. This prevents the pending list from
        growing unbounded when agents go offline without resolving.
        """
        with self._file_lock(self._pending_replies_path()):
            replies = self._read_pending_replies_unlocked(for_mutation=True)
            now = time.time()
            changed = False
            kept = []
            for item in replies:
                if item.get("status") == "pending":
                    raw_created_at = item.get("created_at", 0)
                    if isinstance(raw_created_at, bool) or not isinstance(
                        raw_created_at, (int, float)
                    ):
                        expired = True
                    else:
                        try:
                            created_at = float(raw_created_at)
                        except OverflowError:
                            expired = True
                        else:
                            expired = not math.isfinite(created_at) or (
                                now - created_at > self.PENDING_REPLY_TTL
                            )
                    if expired:
                        item["status"] = "expired"
                        item["expired_at"] = now
                        changed = True
                kept.append(item)
            if changed:
                # Prune: keep only non-expired entries to prevent unbounded growth
                kept = [r for r in kept if r.get("status") != "expired"]
                self._write_pending_replies_unlocked(kept)
            return [item for item in kept if item.get("status") == "pending"]

    def resolve_reply(
        self,
        *,
        assignee: str,
        evidence: str,
        message_id: str,
        task_id: str = "",
    ) -> bool:
        strong_markers = (
            "task complete",
            "shipped",
            "resolved",
            "verdict",
            "no blockers",
            "review delivered",
            "done",
        )
        if not any(marker in evidence.lower() for marker in strong_markers):
            return False

        with self._file_lock(self._pending_replies_path()):
            replies = self._read_pending_replies_unlocked(for_mutation=True)
            for item in replies:
                if (
                    item.get("assignee") == assignee
                    and item.get("status") == "pending"
                    and (not task_id or item.get("task_id") == task_id)
                ):
                    item["status"] = "resolved"
                    item["resolved_by_message_id"] = message_id
                    item["resolved_at"] = time.time()
                    self._write_pending_replies_unlocked(replies)
                    return True
            return False

    def resolve_pending_reply(
        self,
        message_id: str,
        *,
        reason: str,
        resolution: str = "task_terminalized",
        terminal_status: str = "obsolete",
        resolved_by_message_id: str = "",
    ) -> bool:
        """Resolve one legacy expected reply keyed by outbound message ID."""
        if not message_id or not reason:
            return False
        with self._file_lock(self._pending_replies_path()):
            replies = self._read_pending_replies_unlocked(for_mutation=True)
            for item in replies:
                if (
                    item.get("message_id") == message_id
                    and item.get("status") == "pending"
                ):
                    item["status"] = "resolved"
                    item["resolution"] = resolution
                    item["terminal_status"] = terminal_status
                    item["resolved_reason"] = reason
                    item["resolved_by_message_id"] = resolved_by_message_id
                    item["resolved_at"] = time.time()
                    self._write_pending_replies_unlocked(replies)
                    return True
            return False

    def get_active_for(
        self, identity: str, *, read_errors: Optional[List[str]] = None
    ) -> List[TaskCard]:
        """Get active tasks; append unreadable card IDs to ``read_errors``."""
        result = []
        for f in self._task_files(read_errors):
            card = self._load(f.stem, read_errors=read_errors)
            if (
                card
                and card.assignee == identity
                and card.status == "qa_review"
                and card.qa_review_expired()
            ):
                self.terminalize(
                    card.id,
                    status="obsolete",
                    reason="QA review expired without reviewer action",
                    actor="task-ledger",
                )
                continue
            if (
                card
                and card.assignee == identity
                and card.status in ("active", "standby", "qa_review")
            ):
                result.append(card)
        return sorted(result, key=lambda c: c.priority)

    def get_all(
        self, status: Optional[str] = None, *, read_errors: Optional[List[str]] = None
    ) -> List[TaskCard]:
        """Get readable task cards; append unreadable card IDs when requested."""
        result = []
        for f in self._task_files(read_errors):
            card = self._load(f.stem, read_errors=read_errors)
            if card and (status is None or card.status == status):
                result.append(card)
        return result

    # --- Durable open queue (issue #211) ---------------------------------
    #
    # "open" cards are unassigned work on the shared ledger. They survive
    # hub restarts (plain JSON cards like every other card) and are the
    # pool the idle supervisor pulls from when the coordinator goes idle.

    def _mutate_locked(
        self, task_id: str, mutator, *, return_unchanged: bool = False
    ) -> Optional[TaskCard]:
        """Apply ``mutator`` to a card under its advisory file lock.

        The lock covers load AND save, so read-modify-write sequences like
        claim are atomic across processes. The mutator returns True to
        persist the mutation, or None/False to leave the card untouched.
        When requested, the current card is returned for an unchanged result.
        """
        path = self._task_path(task_id)
        if not path.exists():
            return None
        with self._file_lock(path):
            try:
                card = TaskCard.from_dict(
                    self._load_json_object(path, for_mutation=True)
                )
            except Exception as e:
                logger.warning(
                    "Cannot safely mutate task %s at %s; original bytes were left "
                    "untouched: %s",
                    task_id,
                    path.name,
                    e,
                )
                return None
            if mutator(card) is True:
                card.updated_at = time.time()
                self._write_json_atomic(path, card.to_dict())
                return card
            if return_unchanged:
                return card
        return None

    def enqueue(
        self,
        assigner: str,
        directive: str,
        deliverable: str = "",
        report_to: str = "",
        priority: int = 5,
        timeout: float = 0,
        project: str = "",
    ) -> TaskCard:
        """Add an open (unassigned) card to the durable work queue."""
        required = {
            "assigner": assigner,
            "directive": directive,
        }
        missing = [name for name, value in required.items() if not str(value).strip()]
        if missing:
            raise ValueError("open task requires non-empty " + ", ".join(missing))

        card = TaskCard(
            assigner=assigner,
            assignee="",
            directive=directive,
            deliverable=deliverable,
            report_to=report_to or assigner,
            priority=priority,
            timeout_seconds=timeout,
            status="open",
            cron_active=False,
            project=project,
        )
        self._save(card)
        logger.info(f"Open task {card.id} enqueued by {assigner}: {directive[:60]}")
        return card

    def claim(self, task_id: str, worker: str, project: str = "") -> Optional[TaskCard]:
        """Atomically claim an open card. First claim wins; the loser gets None."""
        if not str(worker).strip():
            return None

        def _claim(card: TaskCard):
            if card.status != "open" or card.assignee:
                return None
            if project and card.project and card.project != project:
                return None
            card.assignee = worker
            card.status = "active"
            card.cron_active = True
            card.last_activity_at = time.time()
            card.add_checkpoint(f"claimed by {worker}")
            return True

        card = self._mutate_locked(task_id, _claim)
        if card:
            logger.info(f"Task {task_id} claimed by {worker}")
        return card

    def claim_next_open(self, worker: str, project: str = "") -> Optional[TaskCard]:
        """Claim the highest-priority open card for ``worker``, if any."""
        for card in self.get_open(project=project):
            claimed = self.claim(card.id, worker, project=project)
            if claimed:
                return claimed
        return None

    def get_open(
        self, project: str = "", *, read_errors: Optional[List[str]] = None
    ) -> List[TaskCard]:
        """Get open (unassigned) cards, highest priority first.

        When supplied, ``read_errors`` receives IDs of unreadable cards.
        """
        result = [
            c
            for c in self.get_all(status="open", read_errors=read_errors)
            if not c.assignee
        ]
        if project:
            result = [c for c in result if not c.project or c.project == project]
        return sorted(result, key=lambda c: (-c.priority, c.created_at))

    def get_stalled(
        self,
        threshold_seconds: float,
        now: Optional[float] = None,
        *,
        read_errors: Optional[List[str]] = None,
    ) -> List[TaskCard]:
        """Get active cards with no worker activity past the threshold.

        Freshness comes from last_activity_at (claim/checkpoint/touch);
        cards written before that field existed fall back to updated_at.
        """
        now = time.time() if now is None else now
        stalled = []
        for card in self.get_all(status="active", read_errors=read_errors):
            # Snoozed cards explicitly opt out of reminder and stall handling
            # until the caller's clock reaches their expiry.
            if card.snoozed_until > now:
                continue
            ref = card.last_activity_at or card.updated_at
            if ref > 0 and (now - ref) > threshold_seconds:
                stalled.append(card)
        return sorted(stalled, key=lambda c: c.last_activity_at or c.updated_at)

    def requeue_stalled(self, task_id: str, reason: str = "") -> Optional[TaskCard]:
        """Return a stalled active card to the open queue, unassigned."""
        previous_holder: List[str] = []

        def _requeue(card: TaskCard):
            if card.status != "active":
                return None
            previous = card.assignee
            previous_holder.append(previous)
            card.status = "open"
            card.assignee = ""
            card.stall_count += 1
            card.reassignments += 1
            card.cron_active = False
            card.last_activity_at = 0.0
            card.add_checkpoint(
                f"requeued to open queue (was {previous or 'unassigned'}):"
                f" {reason or 'stall timeout'}"
            )
            return True

        card = self._mutate_locked(task_id, _requeue)
        if card:
            logger.info(
                "Task %s requeued to open queue (was %s): %s",
                task_id,
                previous_holder[0] if previous_holder else "unassigned",
                reason or "stall timeout",
            )
        return card

    def checkpoint(self, task_id: str, note: str, data: Optional[Dict] = None) -> bool:
        card = self._load_mutable(task_id, "checkpoint")
        if not card:
            return False
        card.add_checkpoint(note, data)
        card.last_activity_at = time.time()
        self._save(card)
        return True

    # Longest a single snooze may run. Prevents an agent from silencing a
    # task for the rest of the session with one tag.
    MAX_SNOOZE_SECONDS = 3600

    def snooze(self, task_id: str, minutes: float) -> Optional[TaskCard]:
        """Quiet reminders for this task without changing its status.

        The card stays active and stays in the system prompt -- only the
        cron and the checkpoint nudge go quiet. Saved with _save_preserve
        so a snooze does not reset the cron TTL clock.
        """
        card = self._load_mutable(task_id, "snooze")
        if not card:
            return None
        seconds = max(0.0, min(minutes * 60.0, self.MAX_SNOOZE_SECONDS))
        card.snoozed_until = time.time() + seconds
        self._save_preserve(card)
        logger.info(f"Task {card.id} snoozed for {int(seconds / 60)}m")
        return card

    def complete(self, task_id: str, result: str) -> Optional[TaskCard]:
        card = self._load_mutable(task_id, "complete")
        if not card:
            return None
        card.status = "done"
        card.result = result
        card.cron_active = False
        self._save(card)
        logger.info(f"Task {card.id} completed by {card.assignee}")
        return card

    def request_qa(self, task_id: str, result: str) -> Optional[TaskCard]:
        """Mark task as done and request QA review."""
        card = self._load_mutable(task_id, "request_qa")
        if not card:
            return None
        card.status = "qa_review"
        card.result = result
        card.cron_active = False
        card.qa_requested_at = time.time()
        self._save(card)
        return card

    def qa_approve(
        self,
        task_id: str,
        reviewer: str,
        notes: str = "",
        *,
        receipt_review_pending: bool = False,
    ) -> Optional[TaskCard]:
        card = self._load_mutable(task_id, "qa_approve", reviewer)
        if (
            not card
            or card.report_to != reviewer
            or not (
                card.status == "qa_review"
                or (card.status == "closed" and card.qa_receipt_review_pending)
            )
        ):
            return None
        card.status = "closed"
        card.qa_reviewer = reviewer
        card.qa_passed = True
        card.qa_notes = notes
        card.qa_receipt_review_pending = receipt_review_pending
        card.qa_requested_at = None
        card.cron_active = False
        self._save(card)
        return card

    def qa_reject(self, task_id: str, reviewer: str, notes: str) -> Optional[TaskCard]:
        card = self._load_mutable(task_id, "qa_reject", reviewer)
        if (
            not card
            or card.report_to != reviewer
            or card.status not in ("qa_review", "closed")
        ):
            return None
        card.status = "active"  # re-activate for rework
        card.qa_reviewer = reviewer
        card.qa_passed = False
        card.qa_notes = notes
        card.qa_receipt_review_pending = False
        card.qa_requested_at = None
        card.cron_active = True  # re-enable cron
        self._save(card)
        return card

    def cancel(self, task_id: str) -> bool:
        """Compatibility wrapper for the audited cancelled terminal state."""
        return (
            self.terminalize(
                task_id,
                status="cancelled",
                reason="cancelled via task ledger",
            )
            is not None
        )

    def _resolve_replies_for_task(
        self,
        task_id: str,
        *,
        terminal_status: str,
        reason: str,
        message_id: str = "",
    ) -> int:
        with self._file_lock(self._pending_replies_path()):
            replies = self._read_pending_replies_unlocked(for_mutation=True)
            now = time.time()
            resolved = 0
            for item in replies:
                if item.get("task_id") != task_id or item.get("status") != "pending":
                    continue
                item["status"] = "resolved"
                item["resolution"] = "task_terminalized"
                item["terminal_status"] = terminal_status
                item["resolved_reason"] = reason
                item["resolved_by_message_id"] = message_id
                item["resolved_at"] = now
                resolved += 1
            if resolved:
                self._write_pending_replies_unlocked(replies)
            return resolved

    def terminalize(
        self,
        task_id: str,
        *,
        status: str,
        reason: str,
        actor: str = "",
        message_id: str = "",
        preserve_active: bool = False,
    ) -> Optional[TaskCard]:
        """Move a task to an audited, non-cron terminal state.

        Terminalization is idempotent: a stale or duplicate directive cannot
        reopen a finished task or append duplicate audit checkpoints. The
        reason is mandatory so the task does not disappear without an
        explanation. When ``preserve_active`` is true, the active-state guard
        and terminalization are serialized with concurrent claims.
        """
        status = (status or "").strip().lower()
        reason = (reason or "").strip()
        if status not in self.EXPLICIT_TERMINAL_STATUSES:
            raise ValueError(f"unsupported terminal task status: {status!r}")
        if not reason:
            raise ValueError("terminalization reason is required")

        def _apply_terminalization(card: TaskCard) -> None:
            card.status = status
            card.cron_active = False
            card.snoozed_until = 0
            card.terminal_reason = reason
            card.terminal_actor = actor or None
            card.terminal_message_id = message_id or None
            card.terminalized_at = time.time()
            card.add_checkpoint(
                f"task {status}: {reason}",
                {
                    "status": status,
                    "reason": reason,
                    "actor": actor,
                    "message_id": message_id,
                },
            )

        if preserve_active:
            terminalized = False

            def _terminalize_unless_active(card: TaskCard) -> bool:
                nonlocal terminalized
                if card.status in self.TERMINAL_STATUSES or card.status == "active":
                    return False
                _apply_terminalization(card)
                terminalized = True
                return True

            card = self._mutate_locked(
                task_id, _terminalize_unless_active, return_unchanged=True
            )
            if card is None or not terminalized:
                return card
        else:
            card = self._load(task_id, for_mutation=True)
            if not card:
                return None
            if card.status in self.TERMINAL_STATUSES:
                return card
            _apply_terminalization(card)
            self._save(card)

        self._resolve_replies_for_task(
            card.id,
            terminal_status=status,
            reason=reason,
            message_id=message_id,
        )
        logger.info("Task %s terminalized as %s: %s", card.id, status, reason)
        return card

    def get_cron_due(self) -> List[TaskCard]:
        """Get tasks whose cron reminder is due.

        Excludes:
        - Tasks with status != "active" (standby, qa_review, closed, etc.)
        - Tasks with cron_active=False
        - Tasks the assignee snoozed (see snooze())
        - Tasks that have exceeded their cron_ttl_seconds with no updates
          (auto-silences stale tasks to prevent infinite reactivation)
        """
        now = time.time()
        due = []
        for card in self.get_all(status="active"):
            # TTL auto-expire: if no update in cron_ttl_seconds, silence cron
            ttl = card.cron_ttl_seconds if card.cron_ttl_seconds > 0 else 0
            if ttl > 0 and (now - card.updated_at) > ttl:
                self.terminalize(
                    card.id,
                    status="obsolete",
                    reason=(
                        f"task-cron expired after {int(ttl / 3600)}h "
                        "without a checkpoint"
                    ),
                    actor="task-cron",
                )
                continue

            if not card.cron_active:
                continue
            if card.snoozed_until > now:
                continue

            last_update = card.updated_at
            if now - last_update >= card.cron_interval:
                due.append(card)
        return due

    def cleanup_stale(self, max_age_hours: float = 24) -> int:
        cutoff = time.time() - (max_age_hours * 3600)
        count = 0
        for card in self.get_all():
            if (
                card.status
                in ("closed", "failed", "done", "qa_review", "cancelled", "obsolete")
                and card.updated_at < cutoff
            ):
                self._task_path(card.id).unlink(missing_ok=True)
                count += 1
        return count
