"""A Hub stop timeout must not skip screenshot-runner process cleanup."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "readme_shots" / "run.py"
SPEC = importlib.util.spec_from_file_location("readme_shots_run_shutdown", SCRIPT)
RUNNER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = RUNNER
SPEC.loader.exec_module(RUNNER)


def test_hub_stop_timeout_still_terminates_runner_processes(monkeypatch, tmp_path):
    monkeypatch.setattr(RUNNER.os, "environ", RUNNER.os.environ.copy())
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    playwright = types.ModuleType("playwright")
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.Locator = sync_api.Page = object
    sync_api.sync_playwright = lambda: None
    monkeypatch.setitem(sys.modules, "playwright", playwright)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync_api)

    work = tmp_path / "work"
    (work / "python-deps" / "playwright").mkdir(parents=True)
    (work / "browsers" / "chromium-123").mkdir(parents=True)
    dependency_worktree = tmp_path / "dependency-worktree"
    (dependency_worktree / "packages/kollabor-webui/frontend/node_modules").mkdir(parents=True)
    processes, start_limits = [], []

    class FakeProcess:
        def __init__(self, *args, **kwargs):
            self.ended = False
            processes.append(self)

        def poll(self):
            return None if not self.ended else 0

        def terminate(self):
            self.ended = True

        def wait(self, **kwargs):
            self.ended = True

    def run(argv, **kwargs):
        if "--hub" in argv:
            raise subprocess.TimeoutExpired(argv, 15)
        if "--as" in argv:
            (Path(kwargs["env"]["HOME"]) / ".kollab-dev/.kollab/engine.token").write_text("token")
            start_limits.append(kwargs["timeout"])
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(sys, "argv", ["run.py", "--out", str(tmp_path / "out"), "--work", str(work)])
    monkeypatch.setattr(RUNNER.subprocess, "run", run)
    monkeypatch.setattr(RUNNER.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(
        RUNNER.subprocess,
        "check_output",
        lambda *args, **kwargs: f"worktree {dependency_worktree}" if "worktree" in args[0] else "sha",
    )
    monkeypatch.setattr(RUNNER, "prepare_repo", lambda root, home, path: root / "acme-shop")
    monkeypatch.setattr(RUNNER, "wait_http", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        RUNNER,
        "script_story",
        lambda *args: (_ for _ in ()).throw(RuntimeError("capture setup failed")),
    )

    cleanup_calls = []

    def track_cleanup(home, started_processes):
        cleanup_calls.append(list(started_processes))
        for process in started_processes:
            if process.poll() is None:
                process.terminate()

    monkeypatch.setattr(RUNNER, "terminate_owned", track_cleanup)

    with pytest.raises(RuntimeError, match="capture setup failed"):  # the first error, not the clean-up's (#4001)
        RUNNER.main()

    assert start_limits == [180] * 4
    assert cleanup_calls == [processes]
    assert processes and all(process.ended for process in processes)
