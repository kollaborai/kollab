"""The repeat steps run the test files a pull request changes, not those main gained meanwhile (#3618).

Each step's own shell script runs here in a small repository that looks like GitHub's checkout: a
merge of the pull request into a main that moved on after the pull request was opened. A stand-in
for `uv` writes down what the step would have run.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import repeat_changed_tests as repeat

ROOT = Path(__file__).resolve().parents[2]
EVENT_BASE = "${{ github.event.pull_request.base.sha }}"
FROM_MAIN = "tests/unit/test_from_main.py"
FROM_PR = "tests/unit/test_from_pr.py"
VOICE = "packages/kollabor-voice/tests/test_voice.py"
UI_STACK = "tests/integration/test_issue_3160_ui_stack_e2e.py"


def _steps() -> dict[str, dict]:
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
    return {
        step["name"]: step
        for job in ("repeat_changed_tests", "ui_stack")
        for step in jobs[job]["steps"]
        if "BASE_REF" in step.get("env", {})
    }


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    return subprocess.run(
        ["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True
    ).stdout.strip()


def _commit(repo: Path, path: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text("def test_it() -> None: ...\n")
    _git(repo, "add", path)
    _git(repo, "commit", "-qm", path)


def _checkout(repo: Path, *, on_main: str, on_pr: str) -> str:
    """Leave the merge of a pull request into a newer main checked out; return the event's old base."""
    repo.mkdir()
    _git(repo, "init", "-qb", "main")
    _commit(repo, "README.md")
    old_base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "-qc", "pr")
    _commit(repo, on_pr)
    _git(repo, "switch", "-q", "main")
    _commit(repo, on_main)
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "pr")
    return old_base


def _run_step(name: str, repo: Path, old_base: str) -> tuple[int, list[str]]:
    """Run one step's script as GitHub does (bash -e) and return its exit code and its uv calls."""
    step = _steps()[name]
    tools = repo.parent / "tools"
    tools.mkdir(exist_ok=True)
    calls = repo.parent / "calls"
    calls.write_text("")
    for tool, body in {"uv": 'echo "$*" >> "$CALLS"', "nproc": "echo 2"}.items():
        (tools / tool).write_text(f"#!/bin/sh\n{body}\n")
        (tools / tool).chmod(0o755)
    env = {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(repo),
        "CALLS": str(calls),
        "BASE_REF": step["env"]["BASE_REF"].replace(EVENT_BASE, old_base),
    }
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )
    return done.returncode, calls.read_text().splitlines()


def test_only_the_files_of_the_pull_request_are_repeated(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    old_base = _checkout(repo, on_main=FROM_MAIN, on_pr=FROM_PR)
    code, calls = _run_step("Repeat changed Python test files", repo, old_base)
    assert code == 0 and len(calls) == 1
    base = re.search(r"--base (\S+)", calls[0])[1]
    changed = _git(repo, "diff", "--name-only", f"{base}...HEAD")
    assert repeat.select_test_files(changed.splitlines()) == [FROM_PR]


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("Repeat changed voice test files", VOICE),
        ("Repeat the browser checks when they change", UI_STACK),
    ],
)
def test_a_file_that_only_main_changed_is_not_repeated(
    tmp_path: Path, name: str, path: str
) -> None:
    repo = tmp_path / "main_changed_it"
    assert _run_step(name, repo, _checkout(repo, on_main=path, on_pr=FROM_PR)) == (
        0,
        [],
    )

    repo = tmp_path / "pr_changed_it"
    code, calls = _run_step(name, repo, _checkout(repo, on_main=FROM_MAIN, on_pr=path))
    assert code == 0 and calls


@pytest.mark.parametrize("name", sorted(_steps()))
def test_a_checkout_without_the_merge_fails_instead_of_skipping_the_tests(
    tmp_path: Path, name: str
) -> None:
    repo = tmp_path / "repo"
    old_base = _checkout(repo, on_main=FROM_MAIN, on_pr=FROM_PR)
    _git(repo, "switch", "-q", "pr")
    code, calls = _run_step(name, repo, old_base)
    assert code != 0 and calls == []


def test_every_step_with_a_base_is_covered() -> None:
    assert len(_steps()) == 3
