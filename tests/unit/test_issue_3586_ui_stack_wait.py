"""`ui_stack.py up` waits as long as its engine and web UI are still starting, and stops when one has ended (#3586)."""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "readme_shots" / "ui_stack.py"
SPEC = importlib.util.spec_from_file_location("ui_stack_3586", SCRIPT)
ui_stack = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui_stack
SPEC.loader.exec_module(ui_stack)

ENGINE, WEB = 101, 102


@pytest.fixture
def boot(tmp_path, monkeypatch):
    """Run `up` on a clock that only moves when the script sleeps: no build, no server, no network, no real wait."""
    now = [0.0]
    stopped = []

    def built(cmd, **_):
        if "start" in cmd:  # `up` runs the rest of itself inside the file limits
            args = argparse.Namespace(wt=cmd[-5], dir=cmd[-3], python=cmd[-1])
            return subprocess.CompletedProcess(cmd, ui_stack.start(args))
        dist = Path(cmd[-1])
        dist.mkdir()
        (dist / "index.html").write_text("<head></head>")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def run(answers_after=None, ended=None):
        """`answers_after`: seconds until the web UI answers. `ended`: {pid: (second, exit code)}."""
        pids = iter((ENGINE, WEB))

        class Process:
            def __init__(self, *_, **__):
                self.pid, self.returncode = next(pids), None

            def poll(self):
                second, code = (ended or {}).get(self.pid, (None, None))
                if second is not None and now[0] >= second:
                    self.returncode = code
                return self.returncode

        def ask(*_, **__):
            if answers_after is None or now[0] < answers_after:
                raise OSError("connection refused")
            return argparse.Namespace(status=200, close=lambda: None)

        monkeypatch.setattr(ui_stack.subprocess, "Popen", Process)
        monkeypatch.setattr(ui_stack.socket, "create_connection", ask)
        monkeypatch.setattr(ui_stack.urllib.request, "urlopen", ask)
        rc = ui_stack.up(
            argparse.Namespace(
                wt=str(tmp_path / "worktree"),
                dir=str(tmp_path / "stack"),
                python=sys.executable,
            )
        )
        return rc, now[0], stopped

    manifest = tmp_path / "worktree" / ui_stack.STAMPED
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"version": "1.0.0"}\n')
    monkeypatch.setattr(ui_stack.subprocess, "run", built)
    monkeypatch.setattr(ui_stack, "places", lambda *_: [])
    monkeypatch.setattr(ui_stack, "private_hub_cmd", lambda *_, **__: [])
    monkeypatch.setattr(ui_stack, "sandbox_cmd", lambda **_: [])
    monkeypatch.setattr(ui_stack, "node_folder", lambda: "/usr/bin")
    monkeypatch.setattr(ui_stack, "match_bundle_version", lambda _: None)
    ports = iter((7500, 8200))
    monkeypatch.setattr(ui_stack, "free_port", lambda: next(ports))
    monkeypatch.setattr(ui_stack, "demo_session", lambda *_: "session open")
    monkeypatch.setattr(ui_stack, "down", lambda a: stopped.append(a.dir))
    monkeypatch.setattr(ui_stack.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        ui_stack.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds)
    )
    return run


def test_a_slow_computer_gets_the_time_it_needs(boot, capsys):
    rc, _, stopped = boot(answers_after=120)
    assert rc == 0
    assert capsys.readouterr().out.strip() == "http://127.0.0.1:8200"
    assert stopped == []


@pytest.mark.parametrize(
    ("pid", "name", "code"), [(ENGINE, "engine", 1), (WEB, "web", -9)]
)
def test_a_program_that_ended_stops_the_wait_at_once(boot, capsys, pid, name, code):
    rc, waited, stopped = boot(ended={pid: (10, code)})
    assert rc == 3
    assert waited < 15
    said = capsys.readouterr().out
    assert "STACK DID NOT COME UP" in said
    assert f"{name} ended with exit code {code}" in said
    assert len(stopped) == 1


def test_programs_that_never_answer_are_stopped_at_the_limit(boot, capsys):
    rc, waited, stopped = boot()
    assert rc == 3
    assert 300 <= waited <= 310
    said = capsys.readouterr().out
    assert "STACK DID NOT COME UP" in said
    assert "still not ready after 300 seconds" in said
    assert len(stopped) == 1


def test_readiness_after_the_limit_is_rejected(monkeypatch):
    now = [0.0]

    class Process:
        returncode = None

        def poll(self):
            return None

    class Socket:
        def close(self):
            pass

    class Reply:
        status = 200

    def late_reply(*_, **__):
        now[0] = 301.0
        return Reply()

    monkeypatch.setattr(ui_stack.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(ui_stack.socket, "create_connection", lambda *_, **__: Socket())
    monkeypatch.setattr(ui_stack.urllib.request, "urlopen", late_reply)

    assert ui_stack.wait_ready({"engine": Process(), "web": Process()}, 1, "http://localhost")
