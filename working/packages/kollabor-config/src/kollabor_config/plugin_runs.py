"""The table of plugin agent runs (``run/runs.json``) and the limits of one run.

Lives here because both sides use it: the engine adds and reads rows, and the
run's own daemon enforces its limits and writes its end state, so a run that
ends while no engine is running still records how it ended.
"""

import json
import os
import time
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


def add_row(path: Path, row: dict, *, max_running: int | None = None) -> None:
    def change(rows):
        if max_running is not None and sum(r["status"] == "running" for r in rows) >= max_running:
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


def finish_row(path: Path, run_id: str, status: str, **result) -> None:
    """Record how a run ended. The first end state wins."""

    def change(rows):
        for row in rows:
            if row["run_id"] == run_id and row["status"] == "running":
                row["status"] = status
                row["finished_at"] = time.time()
                row["result"] = {
                    "final_text": result.get("final_text", ""),
                    "transcript": result.get("transcript", ""),
                    "error": result.get("error", ""),
                    "usage": {"input": row.get("input", 0), "output": row.get("output", 0)},
                }
                return None, True
        return None, False

    _change(path, change)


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
