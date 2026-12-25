"""A cold Windows scie runtime gets time to initialize before agent checks."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_binary.py"
_spec = importlib.util.spec_from_file_location("kollab_build_binary_issue_2309", SCRIPT)
assert _spec is not None and _spec.loader is not None
build_binary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_binary)


def test_agent_smoke_allows_cold_runtime_initialization(
    tmp_path: Path, monkeypatch: Any
) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []
    statuses = iter(
        [
            "1 agent(s) online:\n\n  lapis *  pid=4242  idle\n",
            "no agents online\n",
        ]
    )

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs))
        args = command[1:]
        if args[:2] == ["--hub", "where"]:
            endpoint = Path(kwargs["cwd"]) / "lapis.sock"
            endpoint.touch()
            return subprocess.CompletedProcess(command, 0, stdout=str(endpoint), stderr="")
        stdout = next(statuses) if args[:2] == ["--hub", "status"] else ""
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(build_binary.subprocess, "run", run)
    monkeypatch.setattr(build_binary.time, "sleep", lambda _: None)

    build_binary.agent_smoke(tmp_path / "kollab.exe")

    detached = next(call for call in calls if call[0][1:] == ["--detached"])
    assert detached[1]["timeout"] == 600
    status = next(call for call in calls if call[0][1:3] == ["--hub", "status"])
    assert status[1]["timeout"] == 60
