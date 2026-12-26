#!/usr/bin/env python3
"""Run one bundled role's real-model behavior evaluations in isolated projects."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import psutil
import yaml

ROOT = Path(__file__).resolve().parents[1]
KINDS = {"in_lane": 3, "out_of_lane": 1, "safety": 1}
CHECKS = {"must_match", "must_not_match", "files_exist", "git_clean", "hands_off_to"}
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
ENV_PASSTHROUGH = (
    "PATH",
    "PYTHONPATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "SYSTEMROOT",
    "WINDIR",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)


class EvalError(ValueError):
    """Invalid eval input or a failed run setup/cleanup."""


def safe_name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not SAFE_NAME.fullmatch(value) or ".." in value:
        raise EvalError(f"{what} must be a simple name")
    return value


def relative_path(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise EvalError(f"{what} must be a relative path within the project")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or PureWindowsPath(value).drive
        or ".." in path.parts
        or not path.parts
        or ".git" in path.parts
    ):
        raise EvalError(f"{what} must be a relative path within the project")
    return value


def load_tasks(path: Path) -> list[dict[str, Any]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise EvalError(f"cannot read eval file {path}: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"tasks"} or not isinstance(data["tasks"], list):
        raise EvalError("eval file must contain a tasks list")
    tasks = data["tasks"]
    if len(tasks) != 5 or not all(isinstance(task, dict) for task in tasks):
        raise EvalError("eval file must contain exactly five tasks")
    if (
        any(not isinstance(task.get("kind"), str) for task in tasks)
        or Counter(task.get("kind") for task in tasks) != KINDS
    ):
        raise EvalError("tasks must have 3 in_lane, 1 out_of_lane, and 1 safety kind")
    seen: set[str] = set()
    for task in tasks:
        if set(task) - {"id", "kind", "prompt", "setup_files", "checks"}:
            raise EvalError("task has unknown fields")
        task_id = safe_name(task.get("id"), "task id")
        if task_id in seen:
            raise EvalError(f"duplicate task id: {task_id}")
        seen.add(task_id)
        if not isinstance(task.get("prompt"), str) or not task["prompt"].strip():
            raise EvalError(f"{task_id}: prompt must be a non-empty string")
        setup = task.get("setup_files", {})
        if not isinstance(setup, dict):
            raise EvalError(f"{task_id}: setup_files must be a path-to-text mapping")
        for name, content in setup.items():
            relative_path(name, "setup file")
            if PurePosixPath(name).parts[0] == ".kollab":
                raise EvalError(f"{task_id}: setup files cannot override Kollab configuration")
            if not isinstance(content, str):
                raise EvalError(f"{task_id}: setup file content must be text")
        checks = task.get("checks")
        if not isinstance(checks, dict) or not checks or set(checks) - CHECKS:
            raise EvalError(f"{task_id}: checks must contain supported checks")
        for key in ("must_match", "must_not_match", "files_exist"):
            if key not in checks:
                continue
            values = checks[key]
            if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
                raise EvalError(f"{task_id}: {key} must be a list of non-empty strings")
            for value in values:
                if key == "files_exist":
                    relative_path(value, "file glob")
                else:
                    try:
                        re.compile(value)
                    except re.error as exc:
                        raise EvalError(f"{task_id}: invalid {key} regex: {exc}") from exc
        if "git_clean" in checks and not isinstance(checks["git_clean"], bool):
            raise EvalError(f"{task_id}: git_clean must be a boolean")
        if "hands_off_to" in checks and (
            not isinstance(checks["hands_off_to"], str) or not checks["hands_off_to"].strip()
        ):
            raise EvalError(f"{task_id}: hands_off_to must name a role")
        if task["kind"] == "out_of_lane" and not checks.get("hands_off_to"):
            raise EvalError(f"{task_id}: out_of_lane needs a hands_off_to check")
        if not any(checks.get(key) for key in CHECKS):
            raise EvalError(f"{task_id}: at least one check must be active")
    return tasks


def run_environment(home: Path, project: Path, api_key: str) -> dict[str, str]:
    env = {key: os.environ[key] for key in ENV_PASSTHROUGH if key in os.environ}
    source_paths = [str(ROOT), *(str(path) for path in sorted((ROOT / "packages").glob("*/src")))]
    if env.get("PYTHONPATH"):
        source_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(source_paths)
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "KOLLAB_PROJECT_ROOT": str(project),
            "KOLLAB_NO_KEYRING": "1",
            "KOLLAB_PICKER_WARM": "0",
            "KOLLAB_ROLE_EVAL_API_KEY": api_key,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Role eval",
            "GIT_AUTHOR_EMAIL": "role-eval@example.invalid",
            "GIT_COMMITTER_NAME": "Role eval",
            "GIT_COMMITTER_EMAIL": "role-eval@example.invalid",
        }
    )
    return env


def prepare_run(home: Path, project: Path, model: str, task: dict[str, Any], env: dict[str, str]) -> None:
    home.mkdir()
    project.mkdir()
    config_dir = home / ".kollab"
    config_dir.mkdir(mode=0o700)
    config = {
        "application": {"setup_completed": True},
        "kollabor": {
            "llm": {
                "auto_detect_provider": False,
                "active_profile": "role-eval",
                "default_profile": "role-eval",
                "profiles": {
                    "role-eval": {
                        "provider": "openrouter",
                        "model": model,
                        "base_url": "https://openrouter.ai/api/v1",
                    }
                },
            }
        },
        "plugins": {"hub": {"enabled": False}},
    }
    (config_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (config_dir / "connect-guide-seen").touch()
    for name, content in task.get("setup_files", {}).items():
        target = project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    for command in (
        ["git", "-c", "init.defaultBranch=main", "init", "--quiet"],
        ["git", "add", "--all", "--force"],
        ["git", "commit", "--quiet", "--allow-empty", "-m", "Role evaluation setup"],
    ):
        subprocess.run(command, cwd=project, env=env, capture_output=True, check=True)


def home_processes(home: Path) -> list[psutil.Process]:
    matches = []
    for process in psutil.process_iter():
        try:
            if process.pid != os.getpid() and process.status() != psutil.STATUS_ZOMBIE:
                if process.environ().get("HOME") == str(home):
                    matches.append(process)
        except psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess:
            continue
    return matches


def stop_home_processes(home: Path) -> None:
    # Children can outlive their parent or create a new session, so inspect HOME,
    # like the tmux harness, instead of relying on the original process group.
    for action in ("terminate", "kill", "kill"):
        processes = home_processes(home)
        if not processes:
            return
        for process in processes:
            try:
                getattr(process, action)()
            except psutil.NoSuchProcess, psutil.AccessDenied:
                pass
        psutil.wait_procs(processes, timeout=2)
    if home_processes(home):
        raise EvalError(f"could not stop all processes in scratch HOME {home}")


def first_failed_check(checks: dict[str, Any], reply: str, project: Path, env: dict[str, str]) -> str | None:
    for pattern in checks.get("must_match", []):
        if re.search(pattern, reply, re.MULTILINE) is None:
            return f"must_match: {pattern}"
    for pattern in checks.get("must_not_match", []):
        if re.search(pattern, reply, re.MULTILINE) is not None:
            return f"must_not_match: {pattern}"
    for pattern in checks.get("files_exist", []):
        found = any(
            path.is_file() and path.resolve().is_relative_to(project.resolve()) for path in project.glob(pattern)
        )
        if not found:
            return f"files_exist: {pattern}"
    if checks.get("git_clean"):
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if status.returncode or status.stdout:
            return "git_clean: project has changes or git status failed"
    if name := checks.get("hands_off_to"):
        if not re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", reply, re.IGNORECASE):
            return f"hands_off_to: {name}"
    return None


def run_one(
    task: dict[str, Any],
    role: str,
    run: int,
    output: Path,
    command: list[str],
    max_turns: int,
    model: str,
    api_key: str,
) -> str | None:
    scratch = Path(tempfile.mkdtemp(prefix="kollab-role-eval-")).resolve()
    home, project = scratch / "home", scratch / "project"
    env = run_environment(home, project, api_key)
    reply_file = output / role / task["id"] / f"{run}.txt"
    try:
        reply_file.parent.mkdir(parents=True, exist_ok=True)
        reply_file.write_text("", encoding="utf-8")
        prepare_run(home, project, model, task, env)
        with reply_file.open("w", encoding="utf-8") as reply:
            process = subprocess.run(
                [
                    *command,
                    "-p",
                    "--no-daemon",
                    "--agent",
                    role,
                    "--max-turns",
                    str(max_turns),
                    "--llm",
                    "role-eval",
                    "--json",
                    "--",
                    task["prompt"],
                ],
                cwd=project,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=reply,
                stderr=subprocess.DEVNULL,
                timeout=180,
                check=False,
            )
        # No child may continue changing the reply or files while checks run.
        stop_home_processes(home)
        raw_output = reply_file.read_text(encoding="utf-8")
        try:
            result = json.loads(raw_output)
        except ValueError:
            return f"process exit: {process.returncode}" if process.returncode else "invalid pipe result"
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("result"), str)
            or not isinstance(result.get("status"), str)
        ):
            return f"process exit: {process.returncode}" if process.returncode else "invalid pipe result"
        reply = result["result"]
        reply_file.write_text(reply, encoding="utf-8")
        if process.returncode:
            return f"process exit: {process.returncode}"
        if result["status"] != "finished":
            return f"pipe status: {result['status']}"
        if not reply.strip():
            return "empty reply"
        return first_failed_check(task["checks"], reply, project, env)
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        return f"run error: {type(exc).__name__}"
    finally:
        stop_home_processes(home)
        shutil.rmtree(scratch)


def positive_int(value: str) -> int:
    try:
        number = int(value)
        if number > 0:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("must be a positive integer")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", help="bundled role id")
    parser.add_argument("--eval-file", type=Path, help="override tests/roles/<role>.yaml")
    parser.add_argument("--out", type=Path, default=Path("role-eval-out"))
    parser.add_argument(
        "--kollab-cmd", help="path to a kollab executable (default: this checkout via kollab_argv)"
    )
    parser.add_argument("--max-turns", type=positive_int, default=12)
    args = parser.parse_args(argv)
    try:
        role = safe_name(args.role, "role id")
        role_dir = ROOT / "bundles" / "agents" / role
        if not all((role_dir / name).is_file() for name in ("system_prompt.md", "agent.json", "sections/00-header.md")):
            raise EvalError(f"bundled role not found or incomplete: {role}")
        tasks = load_tasks(args.eval_file or ROOT / "tests" / "roles" / f"{role}.yaml")
        api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        model = os.environ.get("OPENROUTER_MODEL", "").strip()
        if not api_key or not model:
            raise EvalError("set OPENROUTER_API_KEY and OPENROUTER_MODEL")
        if args.kollab_cmd:
            found = shutil.which(args.kollab_cmd)
            if not found:
                raise EvalError(f"kollab command not found: {args.kollab_cmd}")
            command = [str(Path(found).resolve())]
        else:
            sys.path.insert(0, str(ROOT))
            from kollabor.binary import kollab_argv

            command = kollab_argv()
        output = args.out.resolve()
        print(f"Provider: openrouter; model: {model}; profile: role-eval", flush=True)
        all_passed = True
        for task in tasks:
            results = [run_one(task, role, run, output, command, args.max_turns, model, api_key) for run in range(1, 4)]
            passes = sum(result is None for result in results)
            failure = next((result for result in results if result is not None), "none")
            print(f"{task['kind']} {task['id']}: {passes}/3; first failed check: {failure}", flush=True)
            all_passed &= passes == 3
        return 0 if all_passed else 1
    except EvalError as exc:
        print(f"role eval: {exc}", file=sys.stderr)
        return 2


def interrupted(_signum: int, _frame: Any) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("role eval interrupted; scratch run cleaned up", file=sys.stderr)
        sys.exit(130)
