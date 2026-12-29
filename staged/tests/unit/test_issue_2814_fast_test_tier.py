"""Offline unit coverage for issue #2814's fast test selector."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import fast_test_tier as fast_tier


def _write(root: Path, relative: str, content: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _repo(tmp_path: Path, *, extra_tests: int = 0) -> Path:
    root = tmp_path / "repo"
    _write(root, "kollab/__init__.py")
    _write(root, "kollab/service.py", "def parse(value):\n    return value\n")
    _write(
        root,
        "tests/unit/test_service.py",
        "from kollab.service import parse\n\n"
        "def test_parse():\n    assert parse('x') == 'x'\n",
    )
    for index in range(extra_tests):
        _write(
            root,
            f"tests/unit/test_extra_{index:02}.py",
            "from kollab.service import parse\n\n"
            f"def test_extra_{index:02}():\n    assert parse('x') == 'x'\n",
        )
    return root


def _history(*entries: tuple[str, int]) -> dict[str, Any]:
    return {
        "schema_version": fast_tier._HISTORY_SCHEMA,
        "source_to_tests": {
            "kollab/service.py": [
                {"test": test, "score": score, "issues": [2814]}
                for test, score in entries
            ]
        },
    }


def test_graph_reaches_unit_test_through_source_import(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    graph = fast_tier.build_import_graph(root)

    assert graph.dependents["kollab/service.py"] == {"tests/unit/test_service.py"}
    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.graph_tests == ("tests/unit/test_service.py",)
    assert result.selected_tests == ("tests/unit/test_service.py",)
    assert result.fallback_reason is None


def test_runtime_resource_glob_does_not_hide_static_source_edges(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "kollab/cli.py",
        "from pathlib import Path\n"
        "from kollab.service import parse\n\n"
        "def data_files(root: Path):\n    return sorted(root.glob('*.json'))\n",
    )
    _write(
        root,
        "tests/unit/test_cli.py",
        "from kollab.cli import parse\n\n"
        "def test_cli_parse():\n    assert parse('x') == 'x'\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.graph_tests == (
        "tests/unit/test_cli.py",
        "tests/unit/test_service.py",
    )
    assert result.selected_tests == result.graph_tests
    assert "kollab/cli.py" in fast_tier.build_import_graph(root).directory_scans
    assert result.fallback_reason is None


def test_unknown_dynamic_import_in_affected_caller_falls_back(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "kollab/cli.py",
        "import importlib\n"
        "from kollab.service import parse\n\n"
        "def load_plugin(name):\n    return importlib.import_module(name)\n",
    )
    _write(
        root,
        "tests/unit/test_cli.py",
        "from kollab.cli import parse\n\n"
        "def test_cli_parse():\n    assert parse('x') == 'x'\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.fallback_reason is not None
    assert "kollab/cli.py" in result.fallback_reason
    assert result.uses_full_suite


def test_glob_in_changed_source_falls_back_to_full_unit_suite(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "kollab/service.py",
        "from pathlib import Path\n\n"
        "def parse(value):\n    list(Path(__file__).parent.glob('*.json'))\n    return value\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.fallback_reason is not None
    assert "kollab/service.py" in result.fallback_reason
    assert result.uses_full_suite


def test_ast_walk_is_not_treated_as_a_filesystem_scan(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "kollab/service.py",
        "import ast\n\n"
        "def parse(value):\n    return tuple(ast.walk(ast.parse(value)))\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.fallback_reason is None
    assert "kollab/service.py" not in fast_tier.build_import_graph(root).directory_scans


def test_literal_standard_library_import_is_not_dynamic_graph_uncertainty(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "kollab/service.py",
        "import importlib\n\n"
        "def parse(value):\n    importlib.import_module('os')\n    return value\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.fallback_reason is None
    assert "kollab/service.py" not in fast_tier.build_import_graph(root).dynamic_loaders


def test_local_tier_prefers_a_source_specific_history_test_on_score_ties(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "tests/unit/test_issue_2814_service_parse.py",
        "from kollab.service import parse\n\n"
        "def test_service_parse():\n    assert parse('x') == 'x'\n",
    )
    history = _history(
        ("tests/unit/test_unrelated_history.py", 1),
        ("tests/unit/test_issue_2814_service_parse.py", 1),
    )
    _write(
        root,
        "tests/unit/test_unrelated_history.py",
        "def test_unrelated_history():\n    assert True\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="local",
        history=history,
        local_limit=1,
    )

    assert result.selected_tests == ("tests/unit/test_issue_2814_service_parse.py",)


def test_local_tier_ranks_history_within_graph_candidates(tmp_path: Path) -> None:
    root = _repo(tmp_path, extra_tests=3)
    history = _history(
        ("tests/unit/test_extra_00.py", 1),
        ("tests/unit/test_extra_01.py", 9),
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="local",
        history=history,
        local_limit=1,
    )

    assert result.history_scores == {
        "tests/unit/test_extra_00.py": 1,
        "tests/unit/test_extra_01.py": 9,
    }
    assert result.selected_tests == ("tests/unit/test_extra_01.py",)
    assert len(result.selected_tests) == 1


def test_pre_push_unions_graph_and_related_history_tests(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "tests/unit/test_historical.py",
        "def test_historical():\n    assert True\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(("tests/unit/test_historical.py", 4)),
    )

    assert set(result.graph_tests) == {"tests/unit/test_service.py"}
    assert set(result.history_tests) == {"tests/unit/test_historical.py"}
    assert set(result.selected_tests) == {
        "tests/unit/test_service.py",
        "tests/unit/test_historical.py",
    }


def test_dynamic_execution_in_changed_module_falls_back_to_full_unit_suite(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(root, "kollab/service.py", "exec('value = 1')\n")
    _write(root, "tests/unit/test_other.py", "def test_other():\n    assert True\n")

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="local",
        history=_history(("tests/unit/test_service.py", 3)),
    )

    assert result.uses_full_suite
    assert "dynamic import/execution" in str(result.fallback_reason)
    assert set(result.selected_tests) == {
        "tests/unit/test_service.py",
        "tests/unit/test_other.py",
    }


def test_glob_in_affected_test_is_uncertain_and_falls_back(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(
        root,
        "tests/unit/test_service.py",
        "from pathlib import Path\n"
        "from kollab.service import parse\n\n"
        "def test_parse(tmp_path):\n"
        "    list(tmp_path.rglob('*.py'))\n"
        "    assert parse('x') == 'x'\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.uses_full_suite
    assert "tests/unit/test_service.py" in str(result.fallback_reason)


def test_parse_failure_in_graph_falls_back(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root, "kollab/broken.py", "def incomplete(:\n")

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.uses_full_suite
    assert "could not parse kollab/broken.py" in str(result.fallback_reason)


def test_shared_conftest_change_falls_back(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root, "tests/unit/conftest.py", "# shared fixture\n")

    result = fast_tier.select_tests(
        root,
        ["tests/unit/conftest.py"],
        tier="local",
        history=_history(),
    )

    assert result.uses_full_suite
    assert "shared pytest configuration" in str(result.fallback_reason)


def test_affected_shared_conftest_forces_full_unit_suite(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root, "tests/unit/conftest.py", "from kollab.service import parse\n")
    _write(
        root,
        "tests/unit/test_service.py",
        "def test_fixture_consumer():\n    assert True\n",
    )

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="local",
        history=_history(("tests/unit/test_service.py", 100)),
    )

    assert result.graph_tests == ()
    assert result.history_tests == ("tests/unit/test_service.py",)
    assert result.uses_full_suite
    assert "affected shared pytest configuration" in str(result.fallback_reason)
    assert "tests/unit/conftest.py" in str(result.fallback_reason)


def test_unresolved_changed_source_falls_back(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root, "kollab/unused.py", "def f():\n    return 1\n")

    result = fast_tier.select_tests(
        root,
        ["kollab/unused.py"],
        tier="local",
        history=_history(),
    )

    assert result.uses_full_suite
    assert "no unit test is statically or historically tied" in str(
        result.fallback_reason
    )


def test_documentation_only_change_selects_no_tests(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    result = fast_tier.select_tests(
        root,
        ["docs/testing/fast-tier.md", "changes/2814.added.md"],
        tier="local",
        history=_history(),
    )

    assert result.documentation_only
    assert result.selected_tests == ()
    assert result.fallback_reason is None


def test_full_tier_returns_all_unit_test_files(tmp_path: Path) -> None:
    root = _repo(tmp_path, extra_tests=2)
    result = fast_tier.select_tests(
        root,
        [],
        tier="full",
        history={},
    )

    assert result.uses_full_suite
    assert len(result.selected_tests) == 3
    assert set(result.selected_tests) == set(fast_tier.unit_test_files(root))


def test_history_index_uses_bug_and_flake_issues_from_git_log() -> None:
    issues = [
        {"number": 11, "title": "Bug report", "labels": [{"name": "bug"}]},
        {"number": 12, "title": "Flaky timing", "labels": []},
        {"number": 13, "title": "Feature request", "labels": []},
    ]
    history = (
        "\x1eabc\t1700000000\tfix: regression path (#11)\n"
        "kollab/service.py\ntests/unit/test_service.py\n"
        "\x1edef\t1700001000\ttest: catch flake (#12)\n"
        "kollab/service.py\ntests/unit/test_service.py\n"
        "\x1eghi\t1700002000\tfeat: unrelated (#13)\n"
        "kollab/other.py\ntests/unit/test_other.py\n"
    )

    index = fast_tier.build_history_index(issues, history)

    assert index["indexed_issue_count"] == 2
    assert index["source_to_tests"]["kollab/service.py"] == [
        {
            "test": "tests/unit/test_service.py",
            "score": 0,
            "issues": ["11", "12"],
            "latest_commit_time": 1700001000,
        }
    ]
    assert "kollab/other.py" not in index["source_to_tests"]


def test_refresh_history_uses_gh_and_git_and_writes_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    outputs = [
        json.dumps(
            [{"number": 11, "title": "Bug report", "labels": [{"name": "bug"}]}]
        ),
        "\x1eabc\t1700000000\tfix: regression (#11)\n"
        "kollab/service.py\ntests/unit/test_service.py\n",
    ]

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, outputs.pop(0), "")

    monkeypatch.setattr(fast_tier.subprocess, "run", fake_run)
    destination = tmp_path / "docs/testing/history.json"
    index = fast_tier.refresh_history_index(tmp_path, destination)

    assert calls[0][:3] == ["gh", "issue", "list"]
    assert calls[1][:2] == ["git", "log"]
    assert json.loads(destination.read_text(encoding="utf-8")) == index
    assert index["indexed_issue_count"] == 1


def test_failed_history_refresh_preserves_existing_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "history.json"
    destination.write_text("old", encoding="utf-8")

    def fail_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, args[0], stderr="offline")

    monkeypatch.setattr(fast_tier.subprocess, "run", fail_run)
    with pytest.raises(subprocess.CalledProcessError):
        fast_tier.refresh_history_index(tmp_path, destination)

    assert destination.read_text(encoding="utf-8") == "old"


def test_invalid_history_schema_is_rejected(tmp_path: Path) -> None:
    index = tmp_path / "history.json"
    index.write_text('{"schema_version":99}', encoding="utf-8")

    with pytest.raises(ValueError, match="unsupported history index schema"):
        fast_tier.load_history_index(index)


def test_malformed_history_entries_fall_back_to_full_suite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(tmp_path)
    history = root / "malformed-history.json"
    history.write_text(
        json.dumps(
            {
                "schema_version": fast_tier._HISTORY_SCHEMA,
                "source_to_tests": {"kollab/service.py": "not-a-test-list"},
            }
        ),
        encoding="utf-8",
    )

    result = fast_tier.main(
        [
            "--root",
            str(root),
            "--files",
            "kollab/service.py",
            "--history-index",
            str(history),
        ]
    )

    output = capsys.readouterr().out
    assert result == 0
    assert "Full unit suite fallback: historical issue index is missing or invalid" in output
    assert "tests/unit/test_service.py" in output


def test_pytest_run_uses_scratch_home_and_disables_keyring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, Any] = {}
    host_environment = {
        "KOLLAB_RUNTIME_CHANNEL": "dev",
        "KOLLAB_RUNTIME_ORIGINAL_HOME": str(tmp_path / "host-dev-home"),
        "KOLLAB_HUB_PROJECT_SCOPED": "0",
        "KOLLAB_PROJECT_ROOT": str(tmp_path / "host-project"),
        "MCP_HOME": str(tmp_path / "host-mcp"),
        "PYTEST_ADDOPTS": "--deselect=*",
        "PYTHONPATH": str(tmp_path / "host-pythonpath"),
    }
    for key, value in host_environment.items():
        monkeypatch.setenv(key, value)

    class FakeProcess:
        returncode = 0

        def communicate(self, timeout: float | None = None) -> tuple[str, None]:
            observed["timeout"] = timeout
            return "2 passed", None

    def fake_popen(command: list[str], **kwargs: Any) -> FakeProcess:
        observed["command"] = command
        observed["home"] = kwargs["env"]["HOME"]
        observed["no_keyring"] = kwargs["env"]["KOLLAB_NO_KEYRING"]
        observed["env"] = kwargs["env"]
        observed["cwd"] = kwargs["cwd"]
        return FakeProcess()

    monkeypatch.setattr(fast_tier.subprocess, "Popen", fake_popen)
    selection = fast_tier.Selection(
        "local",
        ("kollab/service.py",),
        ("tests/unit/test_service.py",),
        (),
        {},
        ("tests/unit/test_service.py",),
        None,
        False,
        0.1,
    )

    assert fast_tier._run_pytest(tmp_path, selection, timeout=5.0) == 0
    assert observed["home"] != str(Path.home())
    assert observed["no_keyring"] == "1"
    environment = observed["env"]
    assert environment["KOLLAB_RUNTIME_CHANNEL"] == "stable"
    assert environment["KOLLAB_HUB_PROJECT_SCOPED"] == "1"
    assert environment["KOLLAB_PROJECT_ROOT"] == str(tmp_path.resolve())
    assert Path(environment["PATH"].split(os.pathsep)[0]) == Path(sys.executable).parent
    assert Path(environment["XDG_CONFIG_HOME"]).is_relative_to(
        Path(environment["HOME"])
    )
    assert Path(environment["XDG_DATA_HOME"]).is_relative_to(Path(environment["HOME"]))
    assert Path(environment["XDG_CACHE_HOME"]).is_relative_to(Path(environment["HOME"]))
    for key in (
        "KOLLAB_RUNTIME_ORIGINAL_HOME",
        "MCP_HOME",
        "PYTEST_ADDOPTS",
        "PYTHONPATH",
    ):
        assert key not in environment
    assert observed["cwd"] == tmp_path
    assert "tests/unit/test_service.py" in observed["command"]
    assert observed["timeout"] == 5.0


def test_default_local_budget_is_strictly_below_thirty_seconds() -> None:
    assert fast_tier._LOCAL_DEFAULT_BUDGET_SECONDS < 30


def test_local_cli_rejects_a_budget_of_thirty_seconds_or_more() -> None:
    with pytest.raises(SystemExit) as exc_info:
        fast_tier.main(
            [
                "--files",
                "scripts/pr_gates_dod.py",
                "--budget-seconds",
                "30",
            ]
        )

    assert exc_info.value.code == 2


def test_local_timeout_is_reported_as_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class TimedOutProcess:
        pid = 42
        returncode = -15
        calls = 0

        def communicate(self, timeout: float | None = None) -> tuple[str, None]:
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("pytest", timeout)
            return "", None

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    fake_process = TimedOutProcess()
    monkeypatch.setattr(fast_tier.subprocess, "Popen", lambda *a, **k: fake_process)
    monkeypatch.setattr(fast_tier.os, "killpg", lambda *a, **k: None, raising=False)
    selection = fast_tier.Selection(
        "local",
        ("kollab/service.py",),
        ("tests/unit/test_service.py",),
        (),
        {},
        ("tests/unit/test_service.py",),
        None,
        False,
        0.1,
    )

    assert fast_tier._run_pytest(tmp_path, selection, timeout=0.01) == 124


def test_timeout_result_is_bounded_when_child_keeps_stdout_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class FakePipe:
        closed = False

        def close(self) -> None:
            self.closed = True

    class StuckProcess:
        pid = 42
        returncode = -9

        def __init__(self) -> None:
            self.calls = 0
            self.wait_timeout: float | None = None
            self.stdout = FakePipe()

        def communicate(self, timeout: float | None = None) -> tuple[bytes, None]:
            self.calls += 1
            raise subprocess.TimeoutExpired("pytest", timeout, output=b"partial output")

        def wait(self, timeout: float | None = None) -> int:
            self.wait_timeout = timeout
            return self.returncode

        def kill(self) -> None:
            pass

        def terminate(self) -> None:
            pass

    process = StuckProcess()
    monkeypatch.setattr(fast_tier.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(fast_tier.os, "killpg", lambda *a, **k: None, raising=False)
    selection = fast_tier.Selection(
        "local",
        ("kollab/service.py",),
        (),
        (),
        {},
        ("tests/unit/test_service.py",),
        None,
        False,
        0.1,
    )

    assert fast_tier._run_pytest(tmp_path, selection, timeout=0.01) == 124
    assert process.calls == 3
    assert process.stdout.closed
    assert process.wait_timeout is not None
    assert "partial output" in capsys.readouterr().out


def test_windows_timeout_uses_group_creation_and_tree_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeProcess:
        pid = 42

        def __init__(self) -> None:
            self.signals: list[int] = []
            self.terminated = False
            self.killed = False

        def send_signal(self, value: int) -> None:
            self.signals.append(value)

        def terminate(self) -> None:
            self.terminated = True

        def kill(self) -> None:
            self.killed = True

    process = FakeProcess()
    commands: list[tuple[list[str], dict[str, Any]]] = []
    monkeypatch.setattr(
        fast_tier.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False
    )
    monkeypatch.setattr(fast_tier.signal, "CTRL_BREAK_EVENT", 1, raising=False)

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(fast_tier.subprocess, "run", fake_run)

    assert fast_tier._process_group_options(platform="nt") == {"creationflags": 0x200}
    fast_tier._terminate_process_tree(process, force=False, platform="nt")
    fast_tier._terminate_process_tree(process, force=True, platform="nt")

    assert process.signals == [1]
    assert not process.terminated
    assert not process.killed
    command, options = commands[0]
    assert command[-4:] == ["/PID", "42", "/T", "/F"]
    assert command[0].lower().endswith("taskkill.exe")
    assert options["check"] is False
    assert options["timeout"] <= 1


@pytest.mark.skipif(os.name != "nt", reason="requires Windows process semantics")
def test_windows_tree_kill_closes_stdout_inherited_by_child() -> None:
    parent_code = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print('parent-ready', flush=True)\n"
        "time.sleep(60)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", parent_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "parent-ready"
        fast_tier._terminate_process_tree(process, force=True, platform="nt")
        process.communicate(timeout=2)
    finally:
        if process.poll() is None:
            fast_tier._terminate_process_tree(process, force=True, platform="nt")
            process.kill()


def test_import_graph_cache_reuses_and_invalidates_by_content(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    first = fast_tier.build_import_graph(root)
    second = fast_tier.build_import_graph(root)

    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.dependencies == first.dependencies
    assert (root / ".pytest_cache" / fast_tier._GRAPH_CACHE_NAME).is_file()

    _write(root, "kollab/other.py", "def value():\n    return 1\n")
    _write(
        root,
        "tests/unit/test_service.py",
        "from kollab.other import value\n\n"
        "def test_value():\n    assert value() == 1\n",
    )
    changed = fast_tier.build_import_graph(root)

    assert changed.cache_hit is False
    assert "tests/unit/test_service.py" in changed.dependents["kollab/other.py"]


def test_corrupt_import_graph_cache_is_rebuilt(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    cache = root / ".pytest_cache" / fast_tier._GRAPH_CACHE_NAME
    cache.parent.mkdir(parents=True)
    cache.write_text("not json", encoding="utf-8")

    graph = fast_tier.build_import_graph(root)

    assert graph.cache_hit is False
    assert not graph.errors
    assert "tests/unit/test_service.py" in graph.dependents["kollab/service.py"]


def test_graph_cache_temp_symlink_cannot_overwrite_outside_target(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    graph = fast_tier.build_import_graph(root)
    cache = root / ".pytest_cache" / fast_tier._GRAPH_CACHE_NAME
    cache.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("leave this untouched", encoding="utf-8")
    predictable_temp = cache.with_name(f"{cache.name}.{fast_tier.os.getpid()}.tmp")
    try:
        predictable_temp.symlink_to(outside)
    except OSError, NotImplementedError:
        pytest.skip("symlink creation is unavailable on this platform")

    fast_tier._write_graph_cache(cache, "fresh-fingerprint", graph)

    assert outside.read_text(encoding="utf-8") == "leave this untouched"
    assert json.loads(cache.read_text(encoding="utf-8"))["fingerprint"] == (
        "fresh-fingerprint"
    )


def test_full_cli_does_not_require_git_base_or_history(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(tmp_path, extra_tests=1)

    result = fast_tier.main(["--root", str(root), "--tier", "full", "--json"])
    report = json.loads(capsys.readouterr().out)

    assert result == 0
    assert report["selected_test_file_count"] == 2
    assert report["full_suite_fallback"] is False


def test_missing_history_index_forces_full_selection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(tmp_path)

    result = fast_tier.main(
        [
            "--root",
            str(root),
            "--files",
            "kollab/service.py",
            "--history-index",
            "missing-history.json",
            "--json",
        ]
    )
    report = json.loads(capsys.readouterr().out)

    assert result == 0
    assert report["full_suite_fallback"] is True
    assert report["fallback_reason"] == "historical issue index is missing or invalid"
    assert report["selected_tests"] == ["tests/unit/test_service.py"]


def test_json_and_run_flags_cannot_produce_mixed_output() -> None:
    with pytest.raises(SystemExit, match="2"):
        fast_tier.main(["--json", "--run"])


def test_unresolved_unit_import_matching_changed_module_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path)
    uncertain_graph = fast_tier.ImportGraph(
        dependencies={
            "kollab/service.py": set(),
            "tests/unit/test_service.py": set(),
        },
        dependents={},
        module_index={"kollab.service": "kollab/service.py"},
        module_names={"kollab/service.py": "kollab.service"},
        dynamic_loaders=set(),
        unresolved_imports={"tests/unit/test_service.py": {"kollab.service.missing"}},
        errors=(),
        elapsed_seconds=0.01,
    )
    monkeypatch.setattr(fast_tier, "build_import_graph", lambda _root: uncertain_graph)

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py"],
        tier="pre-push",
        history=_history(),
    )

    assert result.uses_full_suite
    assert "unresolved unit-test import may refer" in str(result.fallback_reason)


def test_uncovered_changed_source_forces_full_even_when_sibling_has_tests(
    tmp_path: Path,
) -> None:
    root = _repo(tmp_path)
    _write(root, "kollab/unused.py", "def f():\n    return 1\n")

    result = fast_tier.select_tests(
        root,
        ["kollab/service.py", "kollab/unused.py"],
        tier="local",
        history=_history(("tests/unit/test_service.py", 3)),
    )

    assert result.uses_full_suite
    assert "kollab/unused.py" in str(result.fallback_reason)
