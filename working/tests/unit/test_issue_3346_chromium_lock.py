from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
# `flock [-n] <file> <command..>` of util-linux, which macOS does not have (#3524). The lock goes with the command.
FLOCK = """
import fcntl, os, sys
now = sys.argv[1] == "-n"
file, *command = sys.argv[1 + now:]
lock = open(file, "a")
os.set_inheritable(lock.fileno(), True)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if now else 0))
except BlockingIOError:
    sys.exit(1)
os.execvp(command[0], command)
"""


@pytest.mark.parametrize("workflow,step_name", [
    ("ci.yml", "Install Chromium for browser acceptance"),
    ("store-browser-proof.yml", "Install the lockfile-pinned Playwright Chromium"),
])
def test_retry_waits_for_leftover_package_lock(tmp_path, workflow, step_name):
    data = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())
    step = next(step for job in data["jobs"].values() for step in job.get("steps", [])
                if step.get("name") == step_name)
    lock, flock = tmp_path / "lock", tmp_path / "flock"
    (tmp_path / "flock.py").write_text(FLOCK)
    flock.write_text(f'#!/bin/sh\nexec {shlex.join([sys.executable, f"{flock}.py"])} "$@"\n')
    flock.chmod(0o755)
    holder = subprocess.Popen(
        [str(flock), str(lock), "sh", "-c", "echo ready; exec /bin/sleep 300"],
        stdout=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        assert holder.stdout.readline().strip() == "ready"
        commands = {
            "timeout": 'shift 2\nexec "$@"\n',
            "npx": '''
echo attempt >> "$ATTEMPTS"
if [ "$(wc -l < "$ATTEMPTS")" -eq 1 ]; then exit 124; fi
flock -n "$LOCK" true
''',
            "sudo": 'exec "$@"\n',
            "fuser": '''
if flock -n "$LOCK" true; then exit 1; fi
kill -- "-$HOLDER"
exit 0
''',
            "sleep": 'exit 0\n',
            "dpkg": 'echo configured >> "$CONFIGURED"\n',
        }
        for name, body in commands.items():
            path = tmp_path / name
            path.write_text("#!/bin/bash\n" + body)
            path.chmod(0o755)
        env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
                   ATTEMPTS=str(tmp_path / "attempts"), LOCK=str(lock),
                   HOLDER=str(holder.pid), CONFIGURED=str(tmp_path / "configured"))
        result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]],
                                cwd=ROOT / "packages/kollabor-webui/frontend", env=env,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stdout + result.stderr
        assert (tmp_path / "attempts").read_text().splitlines() == ["attempt", "attempt"]
        assert (tmp_path / "configured").read_text().splitlines() == ["configured"]
    finally:
        try:
            os.killpg(holder.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # macOS refuses a signal to a group that has ended
            pass
        holder.wait()
        holder.stdout.close()
