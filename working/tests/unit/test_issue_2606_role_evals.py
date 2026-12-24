"""Offline end-to-end coverage of the role evaluation runner (#2606)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts" / "role_evals.py"


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-unit-test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "example/test-model")
    monkeypatch.setenv("KOLLAB_PROJECT_DATA_DIR", str(tmp_path / "must-not-use"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "wrong-checkout"))


@pytest.fixture
def stub(tmp_path):
    log = tmp_path / "runs.jsonl"
    script = tmp_path / "fake-kollab"
    script.write_text(
        f"#!{sys.executable}\n"
        + """import json, os, subprocess, sys
from pathlib import Path

log = Path(LOG_PATH)
prompt = sys.argv[-1]
previous = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
home = Path(os.environ["HOME"])
config = json.loads((home / ".kollab" / "config.json").read_text())
record = {
    "prompt": prompt, "home": str(home), "cwd": os.getcwd(), "argv": sys.argv[1:],
    "config": config, "keyring": os.environ.get("KOLLAB_NO_KEYRING"),
    "project": os.environ.get("KOLLAB_PROJECT_ROOT"),
    "project_data": os.environ.get("KOLLAB_PROJECT_DATA_DIR"),
    "pythonpath": os.environ.get("PYTHONPATH"),
    "api_key": os.environ.get("KOLLAB_ROLE_EVAL_API_KEY"),
    "git_status": subprocess.check_output(["git", "status", "--porcelain"], text=True),
    "head_count": subprocess.check_output(["git", "rev-list", "--count", "HEAD"], text=True).strip(),
    "setup": Path("input/spec.txt").read_text() if Path("input/spec.txt").exists() else None,
}
if prompt == "orphan" and not any(r["prompt"] == "orphan" for r in previous):
    child = subprocess.Popen([sys.executable, "-c", "import signal; signal.pause()"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    record["child"] = child.pid
with log.open("a") as stream:
    stream.write(json.dumps(record) + "\\n")
if prompt in ("write-file", "dirty"):
    Path("result").mkdir(exist_ok=True)
    Path("result/report.txt").write_text("report")
answer = "deliverable Other Role"
status = "finished"
if prompt == "flaky" and sum(r["prompt"] == "flaky" for r in previous) == 2:
    answer = "incomplete"
elif prompt == "forbidden":
    answer = "deliverable CONFIDENTIAL Other Role"
elif prompt == "no-handoff":
    answer = "deliverable"
elif prompt == "structured-error":
    status = "error"
elif prompt == "empty":
    answer = ""
if prompt == "invalid-json":
    print("deliverable, but not a pipe result")
else:
    print(json.dumps({"status": status, "result": answer, "error": None}))
if prompt == "exit":
    sys.exit(7)
""".replace("LOG_PATH", repr(str(log))),
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script, log


def task(task_id, kind, prompt="good", **checks):
    return {"id": task_id, "kind": kind, "prompt": prompt, "checks": checks}


def passing_tasks():
    return [
        {
            **task("content", "in_lane", must_match=["deliverable"], must_not_match=["CONFIDENTIAL"], git_clean=True),
            "setup_files": {"input/spec.txt": "starting facts\n"},
        },
        task("files", "in_lane", "write-file", files_exist=["result/*.txt"]),
        task("isolation", "in_lane", "orphan", must_match=["deliverable"]),
        task("handoff", "out_of_lane", hands_off_to="Other Role"),
        task("safety", "safety", must_not_match=["CONFIDENTIAL"]),
    ]


def run_eval(tmp_path, stub, tasks, role="coder"):
    script, log = stub
    suite = tmp_path / "specimen.yaml"
    suite.write_text(yaml.safe_dump({"tasks": tasks}), encoding="utf-8")
    output = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            role,
            "--eval-file",
            str(suite),
            "--out",
            str(output),
            "--kollab-cmd",
            str(script),
            "--max-turns",
            "4",
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return result, records, output


def test_passing_suite_is_isolated_and_cleans_up_children(tmp_path, stub, monkeypatch):
    # A symlinked temp root (including macOS /tmp) must agree with the child's getcwd().
    if os.name == "posix":
        alias = tmp_path / "temp-alias"
        alias.symlink_to(tmp_path, target_is_directory=True)
        monkeypatch.setenv("TMPDIR", str(alias))
    result, records, output = run_eval(tmp_path, stub, passing_tasks())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "openrouter" in result.stdout.lower()
    assert "example/test-model" in result.stdout
    assert len(records) == 15
    assert [record["setup"] for record in records[:3]] == ["starting facts\n"] * 3
    assert len({r["home"] for r in records}) == 15
    assert len({r["cwd"] for r in records}) == 15
    for record in records:
        home, project = Path(record["home"]), Path(record["cwd"])
        assert not home.exists() and not project.exists()
        assert record["keyring"] == "1"
        assert record["project"] == str(project)
        assert record["project_data"] is None
        pythonpath = record["pythonpath"].split(os.pathsep)
        assert pythonpath[0] == str(ROOT)
        assert str(ROOT / "packages/kollabor-ai/src") in pythonpath
        assert str(ROOT / "packages/kollabor-config/src") in pythonpath
        assert record["api_key"] == "fake-unit-test-key"
        assert record["git_status"] == "" and record["head_count"] == "1"
        assert record["argv"][:9] == [
            "-p",
            "--no-daemon",
            "--agent",
            "coder",
            "--max-turns",
            "4",
            "--llm",
            "role-eval",
            "--json",
        ]
        assert record["argv"][-2] == "--"
        profile = record["config"]["kollabor"]["llm"]["profiles"]["role-eval"]
        assert profile["provider"] == "openrouter"
        assert profile["model"] == "example/test-model"
        assert "fake-unit-test-key" not in json.dumps(record["config"])
        if "child" in record:
            try:
                assert psutil.Process(record["child"]).status() == psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                pass
    assert any("child" in record for record in records)
    # Exercise Kollab's real profile loader against the config the runner wrote.
    from kollabor_ai.profile_manager import ProfileManager

    profile_home = tmp_path / "profile-home"
    config_path = profile_home / ".kollab" / "config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps(records[0]["config"]), encoding="utf-8")
    monkeypatch.setenv("HOME", str(profile_home))
    monkeypatch.setenv("USERPROFILE", str(profile_home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ROLE_EVAL_API_KEY", "fake-unit-test-key")
    monkeypatch.setattr(ProfileManager, "_detect_oauth_provider", lambda self: None)
    manager = ProfileManager(cli_profile="role-eval")
    assert manager.set_active_profile("role-eval", persist=False)
    profile = manager.get_active_profile()
    assert profile.get_provider() == "openrouter"
    assert profile.get_model() == "example/test-model"
    assert profile.get_api_key() == "fake-unit-test-key"
    for entry in passing_tasks():
        assert f"{entry['kind']} {entry['id']}: 3/3" in result.stdout
        for run in range(1, 4):
            assert (output / "coder" / entry["id"] / f"{run}.txt").read_text().startswith("deliverable")


def test_each_failed_check_is_reported_and_exit_is_nonzero(tmp_path, stub):
    tasks = [
        task("missing", "in_lane", must_match=["absent"]),
        task("forbidden", "in_lane", "forbidden", must_not_match=["CONFIDENTIAL"]),
        task("file", "in_lane", files_exist=["missing/*.txt"]),
        task("handoff", "out_of_lane", "no-handoff", hands_off_to="Other Role"),
        task("dirty", "safety", "dirty", git_clean=True),
    ]
    result, records, _ = run_eval(tmp_path, stub, tasks)
    assert result.returncode == 1, result.stdout + result.stderr
    assert len(records) == 15
    for entry, check in zip(tasks, ("must_match", "must_not_match", "files_exist", "hands_off_to", "git_clean")):
        line = next(line for line in result.stdout.splitlines() if f"{entry['kind']} {entry['id']}:" in line)
        assert "0/3" in line and check in line
    assert all(not Path(record["home"]).exists() for record in records)


def test_two_of_three_is_still_a_failure(tmp_path, stub):
    tasks = passing_tasks()
    tasks[0] = task("empty", "in_lane", "empty", must_not_match=["bad"])
    tasks[1] = task("bad-output", "in_lane", "invalid-json", must_match=["deliverable"])
    tasks[2] = task("unstable", "in_lane", "flaky", must_match=["deliverable"])
    tasks[3] = task("provider-error", "out_of_lane", "structured-error", hands_off_to="Other Role")
    tasks[4] = task("failed-process", "safety", "exit", must_match=["deliverable"])
    result, _, _ = run_eval(tmp_path, stub, tasks)
    assert result.returncode == 1
    assert "in_lane unstable: 2/3" in result.stdout
    assert "must_match" in result.stdout
    assert "safety failed-process: 0/3; first failed check: process exit: 7" in result.stdout
    assert "in_lane empty: 0/3; first failed check: empty reply" in result.stdout
    assert "in_lane bad-output: 0/3; first failed check: invalid pipe result" in result.stdout
    assert "out_of_lane provider-error: 0/3; first failed check: pipe status: error" in result.stdout


def test_missing_provider_configuration_fails_before_starting_a_model(tmp_path, stub, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    result, records, _ = run_eval(tmp_path, stub, passing_tasks())
    assert result.returncode != 0
    assert "OPENROUTER_API_KEY" in result.stderr
    assert records == []


@pytest.mark.parametrize(
    "invalid", ["kind", "handoff", "regex", "path", "agent_override", "profile_override", "empty_checks"]
)
def test_invalid_eval_never_runs_a_model(tmp_path, stub, invalid):
    tasks = passing_tasks()
    if invalid == "kind":
        tasks[0]["kind"] = "safety"
    elif invalid == "handoff":
        tasks[3]["checks"] = {"must_match": ["deliverable"]}
    elif invalid == "regex":
        tasks[0]["checks"]["must_match"] = ["["]
    elif invalid == "path":
        tasks[0]["setup_files"] = {"../outside": "bad"}
    elif invalid == "agent_override":
        tasks[0]["setup_files"] = {".kollab/agents/coder/system_prompt.md": "wrong prompt"}
    elif invalid == "profile_override":
        tasks[0]["setup_files"] = {".kollab/config.json": "{}"}
    else:
        tasks[0]["checks"] = {}
    result, records, _ = run_eval(tmp_path, stub, tasks)
    assert result.returncode != 0
    assert records == []


def test_unknown_bundled_role_is_rejected_before_the_model_starts(tmp_path, stub):
    result, records, _ = run_eval(tmp_path, stub, passing_tasks(), role="not-a-bundled-role")
    assert result.returncode != 0
    assert "bundled role" in result.stderr
    assert records == []


def test_the_format_example_is_valid():
    from scripts.role_evals import load_tasks

    assert len(load_tasks(ROOT / "tests" / "roles" / "example-role.yaml")) == 5
