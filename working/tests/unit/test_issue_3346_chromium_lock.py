from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("workflow,step_name", [
    ("ci.yml", "Install Chromium for browser acceptance"),
    ("store-browser-proof.yml", "Install the lockfile-pinned Playwright Chromium"),
])
def test_retry_waits_for_leftover_package_lock(tmp_path, workflow, step_name):
    data = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())
    step = next(step for job in data["jobs"].values() for step in job.get("steps", [])
                if step.get("name") == step_name)
    lock = tmp_path / "lock"
    holder = subprocess.Popen(
        ["flock", str(lock), "sh", "-c", "echo ready; exec /bin/sleep 300"],
        stdout=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        assert holder.stdout.readline().strip() == "ready"
        commands = {
            "timeout": 'shift 2\nexec "$@"\n',
            "npx": '''
echo attempt >> "$ATTEMPTS"
if [ "$(wc -l < "$ATTEMPTS")" -eq 1 ]; then exit 124; fi
flock -n "$LOCK" -c true
''',
            "sudo": 'exec "$@"\n',
            "fuser": '''
if flock -n "$LOCK" -c true; then exit 1; fi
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
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stdout + result.stderr
        assert (tmp_path / "attempts").read_text().splitlines() == ["attempt", "attempt"]
        assert (tmp_path / "configured").read_text().splitlines() == ["configured"]
    finally:
        try:
            os.killpg(holder.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        holder.wait()
        holder.stdout.close()
