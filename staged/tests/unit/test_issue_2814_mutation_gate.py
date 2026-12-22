"""Tests that the mutation runner enforces its per-module score policy."""

import subprocess
import sys
from pathlib import Path

import scripts.verification.mutation_gate as mutation_gate
from scripts.verification.mutation_gate import gate_violations, sweep
from scripts.verification.mutation_gate import run as run_tests


def report(
    name: str,
    *,
    killed: int,
    survived: int,
    invalid: int = 0,
    eligible: int | None = None,
) -> dict:
    return {
        "name": name,
        "killed": killed,
        "survived": survived,
        "invalid": invalid,
        "eligible_total": eligible if eligible is not None else killed + survived,
    }


def test_gate_fails_a_module_with_survivors_at_full_score_threshold():
    failures = gate_violations(
        [report("hub-delivery", killed=0, survived=1)],
        min_score=100,
        changed_lines_only=False,
    )

    assert failures == ["hub-delivery: 0.0% is below the 100.0% minimum"]


def test_gate_applies_the_threshold_to_each_module_not_the_aggregate():
    failures = gate_violations(
        [
            report("healthy", killed=10, survived=0),
            report("weak", killed=1, survived=1),
        ],
        min_score=75,
        changed_lines_only=False,
    )

    assert failures == ["weak: 50.0% is below the 75.0% minimum"]


def test_invalid_mutants_block_even_when_score_threshold_is_zero():
    failures = gate_violations(
        [report("config-loader", killed=1, survived=0, invalid=1)],
        min_score=0,
        changed_lines_only=True,
    )

    assert failures == ["config-loader: 1 invalid mutant(s)"]


def test_no_changed_mutation_sites_are_exempt_only_for_changed_line_gate():
    empty = report("hook-executor", killed=0, survived=0, eligible=0)

    assert gate_violations([empty], min_score=100, changed_lines_only=True) == []
    assert gate_violations([empty], min_score=100, changed_lines_only=False) == [
        "hook-executor: no eligible mutants were measured"
    ]


def test_cli_rejects_focus_lines_with_changed_line_gating():
    runner = (
        Path(__file__).resolve().parents[2] / "scripts/verification/mutation_gate.py"
    )
    result = subprocess.run(
        [
            sys.executable,
            str(runner),
            "sweep",
            "--module",
            "hub-delivery",
            "--changed-since",
            "HEAD",
            "--cap",
            "0",
            "--focus-lines",
            "11",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "--focus-lines cannot be combined with --changed-since" in result.stderr


def test_deletion_only_source_change_fails_closed(monkeypatch, tmp_path):
    from contextlib import contextmanager

    module = mutation_gate.CASES["hub-delivery"]["module"]
    module_path = tmp_path / module
    module_path.parent.mkdir(parents=True)
    module_path.write_text("def deliver():\n    return True\n")

    @contextmanager
    def snapshot(_revision, _extra=None):
        yield tmp_path

    monkeypatch.setattr(mutation_gate, "snapshot", snapshot)
    monkeypatch.setattr(mutation_gate, "changed_lines", lambda *_args: set())
    monkeypatch.setattr(
        mutation_gate, "path_changed", lambda *_args: True, raising=False
    )
    monkeypatch.setattr(
        mutation_gate,
        "_mutants_for",
        lambda *_args: [
            mutation_gate.Mutant(module, 2, 4, 2, "const", "True", "False")
        ],
    )

    result = sweep("hub-delivery", 0, "HEAD", changed_since="BASE")

    assert result["eligible_total"] == 0
    assert result["invalid"] == 1
    assert gate_violations([result], min_score=100, changed_lines_only=True) == [
        "hub-delivery: 1 invalid mutant(s)"
    ]


def test_unchanged_module_is_a_noop_for_changed_line_gate(monkeypatch, tmp_path):
    from contextlib import contextmanager

    module = mutation_gate.CASES["hub-delivery"]["module"]
    module_path = tmp_path / module
    module_path.parent.mkdir(parents=True)
    module_path.write_text("def deliver():\n    return True\n")

    @contextmanager
    def snapshot(_revision, _extra=None):
        yield tmp_path

    monkeypatch.setattr(mutation_gate, "snapshot", snapshot)
    monkeypatch.setattr(mutation_gate, "changed_lines", lambda *_args: set())
    monkeypatch.setattr(
        mutation_gate, "path_changed", lambda *_args: False, raising=False
    )
    monkeypatch.setattr(
        mutation_gate,
        "_mutants_for",
        lambda *_args: [
            mutation_gate.Mutant(module, 2, 4, 2, "const", "True", "False")
        ],
    )

    result = sweep("hub-delivery", 0, "HEAD", changed_since="BASE")

    assert result["eligible_total"] == 0
    assert result["invalid"] == 0
    assert gate_violations([result], min_score=100, changed_lines_only=True) == []


def test_snapshot_runner_drops_inherited_service_and_pytest_settings(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("KOLLAB_ROOT_SOCKET", "/tmp/live-root.sock")
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("MCP_SERVER_URL", "http://127.0.0.1:9999")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    monkeypatch.setenv("PYTEST_PLUGINS", "host_plugin")
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "99")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["."]\n'
    )
    captured = {}

    class CompletedProcess:
        pid = 12345
        returncode = 0

        def __init__(self, command, *, env, **_kwargs):
            captured.update(env)
            self.report_path = Path(command[command.index("--junitxml") + 1])

        def communicate(self, timeout=None):
            self.report_path.write_text(
                "<testsuites><testsuite tests='0'/></testsuites>"
            )
            return "", ""

    monkeypatch.setattr(mutation_gate.subprocess, "Popen", CompletedProcess)

    run_tests(tmp_path, [], timeout=5)

    assert "KOLLAB_ROOT_SOCKET" not in captured
    assert "KOLLAB_RUNTIME_CHANNEL" not in captured
    assert "MCP_SERVER_URL" not in captured
    assert not any(key.startswith("PYTEST_") for key in captured)
    assert captured["HOME"] != str(Path.home())
    assert captured["KOLLAB_NO_KEYRING"] == "1"
    assert captured["KOLLAB_PROJECT_ROOT"] == captured["HOME"]
    assert captured["PYTHONPATH"] == str(tmp_path)


def test_snapshot_timeout_terminates_the_process_group(monkeypatch, tmp_path):
    import signal

    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["."]\n'
    )
    popen_calls = []
    signals = []

    class TimedOutProcess:
        pid = 12345

        def __init__(self, command, **kwargs):
            popen_calls.append((command, kwargs))
            self.communicate_calls = 0

        def communicate(self, timeout=None):
            self.communicate_calls += 1
            if self.communicate_calls == 1:
                raise subprocess.TimeoutExpired("pytest", timeout)
            return "", ""

    def fail_if_legacy_run(*_args, **_kwargs):
        raise AssertionError("runner must use Popen for process-tree cleanup")

    monkeypatch.setattr(mutation_gate.subprocess, "Popen", TimedOutProcess)
    if mutation_gate.os.name == "nt":
        monkeypatch.setattr(
            mutation_gate.subprocess,
            "run",
            lambda command, **_kwargs: signals.append(command),
        )
    else:
        monkeypatch.setattr(mutation_gate.subprocess, "run", fail_if_legacy_run)
        monkeypatch.setattr(
            mutation_gate.os, "killpg", lambda pid, sig: signals.append((pid, sig))
        )

    duration, outcomes, count = run_tests(tmp_path, ["test_example.py"], timeout=5)

    assert duration == 5
    assert outcomes["<timeout>"][0] == "error"
    assert count == 0
    if mutation_gate.os.name == "nt":
        assert popen_calls[0][1]["creationflags"] == subprocess.CREATE_NEW_PROCESS_GROUP
        assert signals[0][0:3] == ["taskkill", "/PID", "12345"]
        assert signals[0][3:] == ["/T", "/F"]
    else:
        assert popen_calls[0][1]["start_new_session"] is True
        assert signals == [(12345, signal.SIGTERM)]


def test_deletion_only_diff_has_no_added_lines_but_is_not_a_noop(monkeypatch, tmp_path):
    module = mutation_gate.CASES["hub-delivery"]["module"]
    path = tmp_path / module
    path.parent.mkdir(parents=True)

    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True
        )

    git("init", "-q")
    git("config", "user.email", "mutation-gate@example.invalid")
    git("config", "user.name", "Mutation Gate Test")
    path.write_text("def deliver():\n    return True\n    return False\n")
    git("add", module)
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD").stdout.strip()
    path.write_text("def deliver():\n    return True\n")
    git("add", module)
    git("commit", "-qm", "delete source line")
    revision = git("rev-parse", "HEAD").stdout.strip()
    monkeypatch.setattr(mutation_gate, "ROOT", tmp_path)

    assert mutation_gate.changed_lines(revision, base, module) == set()
    assert mutation_gate.path_changed(revision, base, module) is True
    assert mutation_gate.path_changed(base, base, module) is False
