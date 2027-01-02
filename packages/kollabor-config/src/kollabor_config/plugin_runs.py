"""The table of plugin agent runs (``run/runs.json``) and the limits of one run.

Lives here because both sides use it: the engine adds and reads rows, and the
run's own daemon enforces its limits and writes its end state, so a run that
ends while no engine is running still records how it ended.
"""

import hashlib
import json
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path

from .atomic_write import write_text_atomic
from .file_lock import locked_file

RUN_FILE_ENV = "KOLLAB_PLUGIN_RUN_FILE"
RUN_ID_ENV = "KOLLAB_PLUGIN_RUN_ID"
ENDED = ("done", "timeout", "capped", "failed", "cancelled")


class RunEnded(RuntimeError):
    """The run is over; no further provider request may be made."""


def _change(path: Path, change):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked_file(path.with_name(path.name + ".lock"), private=True):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {"runs": []}
        result, dirty = change(state["runs"])
        if dirty:
            write_text_atomic(path, json.dumps(state))
        return result


def confirmed_process_exit(row: dict) -> bool:
    """A strict, process-identity-bound lifetime check shared by engine and CLI."""
    import psutil

    if row.get("spawning") or row.get("launch_pending"):
        return False
    pid = row.get("pid", 0)
    started = row.get("started_at")
    if type(pid) is not int or pid < 0:
        return False
    if pid == 0:
        return started is None
    if type(started) not in (int, float) or not math.isfinite(started) or started <= 0:
        return False
    try:
        process = psutil.Process(pid)
        if not math.isclose(float(process.create_time()), float(started), rel_tol=0.0, abs_tol=0.02):
            return True
        return not process.is_running() or process.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True
    except (psutil.Error, OSError, ValueError, TypeError):
        return False


@contextmanager
def inactive_agent_runs(path: Path, *, confirmed_exit=confirmed_process_exit):
    """Guard approval-changing/destructive operations with the same admission lock."""
    path = Path(path)
    if any(p.is_symlink() for p in (path.parent.parent.parent, path.parent.parent, path.parent, path)):
        raise ValueError("Plugin run state cannot be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked_file(path.with_name(path.name + ".lock"), private=True):
        if path.is_symlink():
            raise ValueError("Plugin run state cannot be a symlink")
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {"runs": []}
        except (ValueError, UnicodeError) as exc:
            raise ValueError("Cannot determine whether plugin runs are active") from exc
        rows = state.get("runs") if isinstance(state, dict) else None
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.get("status") not in ("running", *ENDED) for row in rows
        ):
            raise ValueError("Cannot determine whether plugin runs are active")
        if any(row["status"] == "running" or row.get("awaiting_resume") or not confirmed_exit(row) for row in rows):
            raise ValueError("Cancel active plugin agent runs first and wait for confirmed exit")
        yield


def add_row(path: Path, row: dict, *, max_running: int | None = None, occupies_slot=None, before_add=None) -> None:
    count_slot = occupies_slot or (lambda r: r["status"] == "running" or bool(r.get("awaiting_resume")))

    def change(rows):
        if before_add is not None:
            before_add()
        if max_running is not None and sum(bool(count_slot(r)) for r in rows) >= max_running:
            raise RunEnded("Plugin already has the most agent runs it may run at once")
        rows.append(row)
        return None, True

    _change(path, change)


def read_row(path: Path, run_id: str) -> dict | None:
    return _change(path, lambda rows: (next((dict(r) for r in rows if r["run_id"] == run_id), None), False))


def running_rows(path: Path) -> list[dict]:
    return _change(path, lambda rows: ([dict(r) for r in rows if r["status"] == "running"], False))


def update_row(path: Path, run_id: str, **fields) -> None:
    """Change a row that is still running; an ended row never changes."""

    def change(rows):
        for row in rows:
            if row["run_id"] == run_id and row["status"] == "running":
                row.update(fields)
                return None, True
        return None, False

    _change(path, change)


SPAWN_GRACE_S = 120


def spawning(row: dict) -> bool:
    """No daemon recorded yet, and it may still appear: the run is not final, whatever its status says."""
    return bool(row.get("spawning")) and time.time() < row.get("created_at", 0) + SPAWN_GRACE_S


def all_rows(path: Path) -> list[dict]:
    return _change(path, lambda rows: ([dict(r) for r in rows], False))


def set_process(path: Path, run_id: str, pid: int, started_at) -> None:
    """Record the daemon even on a run cancelled while it was starting."""

    def change(rows):
        for row in rows:
            if row["run_id"] == run_id:
                row["pid"], row["started_at"], row["spawning"] = pid, started_at, False
                return None, True
        return None, False

    _change(path, change)


def finish_launch(path: Path, run_id: str) -> None:
    def change(rows):
        for row in rows:
            if row["run_id"] == run_id and row.get("launch_pending"):
                row["launch_pending"] = False
                return None, True
        return None, False
    _change(path, change)


def finish_row(path: Path, run_id: str, status: str, *, wait_for_resume: bool = False, **result) -> None:
    """Record how a run ended. The first end state wins."""

    def change(rows):
        for row in rows:
            if row["run_id"] == run_id and row["status"] == "running":
                row["status"] = status
                row["finished_at"] = time.time()
                if (
                    wait_for_resume
                    and status == "done"
                    and row.get("allow_resume")
                    and row["input"] + row["output"] < row["max_tokens"]
                ):
                    row["awaiting_resume"] = True
                    row["resume_deadline"] = min(row["deadline"], time.time() + 300)
                row["result"] = {
                    "final_text": result.get("final_text", ""),
                    "transcript": result.get("transcript", ""),
                    "error": result.get("error", ""),
                    "usage": {"input": row.get("input", 0), "output": row.get("output", 0)},
                }
                return None, True
        return None, False

    _change(path, change)


def resume_row(path: Path, previous: str, new_id: str, key: str, answer: str, revision: str, *, admit=True) -> dict:
    """Atomically admit one successor. Same receipt survives lost HTTP response."""
    digest = hashlib.sha256(answer.encode("utf-8")).hexdigest()

    def change(rows):
        for row in rows:
            if row.get("idempotency_key") == key:
                if (
                    row.get("previous_run_id") != previous
                    or row.get("answer_digest") != digest
                    or row.get("revision") != revision
                ):
                    raise RunEnded("Answer key already bound to another answer")
                return {"run_id": row["run_id"], "session_id": row["session_id"]}, False
        prev = next((r for r in rows if r["run_id"] == previous), None)
        if prev is None or prev.get("revision") != revision:
            raise RunEnded("Previous run is unavailable")
        if (
            not admit
            or not prev.get("awaiting_resume")
            or prev.get("status") != "done"
            or prev.get("successor_run_id")
            or time.time() >= prev.get("resume_deadline", 0)
        ):
            raise RunEnded("Previous turn is not available for an answer")
        remaining = prev["max_tokens"] - prev["input"] - prev["output"]
        if remaining <= 0 or not prev.get("pid") or prev.get("started_at") is None:
            raise RunEnded("Previous turn lacks usable budget or daemon")
        next_row = {
            k: prev[k] for k in ("session_id", "pid", "started_at", "deadline", "allow_resume", "revision",
                                 "folder", "approval", "tools", "labels") if k in prev
        }
        if "plugin" in prev:
            next_row["plugin"] = prev["plugin"]
        next_row.update(run_id=new_id, previous_run_id=previous, idempotency_key=key, answer_digest=digest,
                        brief=answer, created_at=time.time(), status="running", spawning=False, claimed=False,
                        input=0, output=0, max_tokens=remaining)
        prev["awaiting_resume"] = False
        prev["successor_run_id"] = new_id
        rows.append(next_row)
        return {"run_id": new_id, "session_id": prev["session_id"]}, True

    return _change(path, change)


def claim_successor(path: Path, previous: str, *, pid: int, started_at: float) -> str | None:
    """The original daemon is the only consumer. Once claimed, never replay."""
    def change(rows):
        row = next((r for r in rows if r["run_id"] == previous), None)
        next_id = row.get("successor_run_id") if row else None
        successor = next((r for r in rows if r["run_id"] == next_id), None)
        if (successor is None or successor.get("claimed") or successor.get("status") != "running"
                or successor.get("pid") != pid or successor.get("started_at") != started_at):
            return None, False
        successor["claimed"] = True
        return next_id, True
    return _change(path, change)


def release_retained(path: Path, run_id: str, *, strict: bool = False) -> bool:
    """Release a waiting turn without discarding its final result."""
    def change(rows):
        row = next((r for r in rows if r["run_id"] == run_id), None)
        if row is None:
            raise RunEnded("Run not found")
        if strict and (row.get("successor_run_id") or row["status"] == "running"):
            raise RunEnded("Close requires the current completed turn")
        if row.get("awaiting_resume"):
            row["awaiting_resume"] = False
            return True, True
        return False, False
    return _change(path, change)


def cancel_current(path: Path, run_id: str) -> dict:
    """Atomically fence cancellation against a concurrent successor admission."""
    def change(rows):
        row = next((r for r in rows if r["run_id"] == run_id), None)
        if row is None:
            raise RunEnded("Run not found")
        if row.get("successor_run_id"):
            raise RunEnded("Cancel the current successor, not a previous turn")
        if row["status"] == "running" or row.get("awaiting_resume"):
            row["status"] = "cancelled"
            row["awaiting_resume"] = False
            row["finished_at"] = row.get("finished_at", time.time())
            row.setdefault("result", {"final_text": "", "transcript": "", "error": "",
                                       "usage": {"input": row.get("input",0), "output": row.get("output",0)}})
            return dict(row), True
        return dict(row), False
    return _change(path, change)


class RunGuard:
    def __init__(self, path: Path, run_id: str):
        self.path = Path(path)
        self.run_id = run_id

    def row(self) -> dict | None:
        return read_row(self.path, self.run_id)

    def check(self) -> float:
        """Seconds left, or RunEnded once the run is over, late or out of tokens."""
        row = self.row()
        if row is None or row["status"] != "running":
            raise RunEnded("This plugin agent run has ended")
        left = row["deadline"] - time.time()
        if left <= 0:
            self.finish("timeout")
            raise RunEnded("This plugin agent run passed its time limit")
        if row["input"] + row["output"] >= row["max_tokens"]:
            self.finish("capped")
            raise RunEnded("This plugin agent run reached its token limit")
        return left

    def add(self, input_tokens: int, output_tokens: int, model: str = "", provider: str = "",
            cached: int = 0) -> None:
        """`input_tokens` is the provider's prompt count; its `cached` cache reads don't count toward limits (#2637)."""
        cached = min(max(0, int(cached or 0)), max(0, int(input_tokens)))

        def change(rows):
            for row in rows:
                if row["run_id"] == self.run_id:  # tokens spent count even after a cancel
                    row["input"] += max(0, int(input_tokens)) - cached
                    row["cached"] = row.get("cached", 0) + cached
                    row["output"] += max(0, int(output_tokens))
                    if "result" in row:
                        row["result"]["usage"] = {"input": row["input"], "output": row["output"]}
                    if model:
                        row["model"], row["provider"] = model, provider
                    return None, True
            return None, False

        _change(self.path, change)

    def finish(self, status: str, **result) -> None:
        finish_row(self.path, self.run_id, status, **result)


def guard_from_env() -> RunGuard | None:
    path, run_id = os.environ.get(RUN_FILE_ENV), os.environ.get(RUN_ID_ENV)
    return RunGuard(Path(path), run_id) if path and run_id else None
