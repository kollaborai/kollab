from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _browser_steps():
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        workflow = yaml.safe_load(path.read_text()) or {}
        for job in workflow.get("jobs", {}).values():
            for step in job.get("steps", []):
                command = step.get("run", "")
                if "install-playwright-chromium.sh" in command:
                    yield path.name, step.get("name"), command


@pytest.mark.parametrize("failures", [0, 1, 2, 3])
def test_browser_downloads_have_bounded_retries(tmp_path, failures):
    steps = list(_browser_steps())
    assert {name for name, _, _ in steps} >= {"ci.yml", "store-browser-proof.yml"}

    timeout = tmp_path / "timeout"
    timeout.write_text(
        '#!/bin/bash\n'
        '[[ "$1" == "--kill-after=10s" && "$2" == "3m" ]] || exit 99\n'
        'echo timeout >> "$LIMITS"\n'
        'shift 2\n'
        'exec "$@"\n'
    )
    timeout.chmod(0o755)
    sudo = tmp_path / "sudo"
    sudo.write_text("#!/bin/bash\nexit 0\n")
    sudo.chmod(0o755)
    npx = tmp_path / "npx"
    npx.write_text(
        '#!/bin/bash\n'
        '[[ "$*" == "playwright-core install --with-deps chromium" ]] || exit 98\n'
        'echo attempt >> "$ATTEMPTS"\n'
        'count=$(wc -l < "$ATTEMPTS")\n'
        '(( count > FAILURES ))\n'
    )
    npx.chmod(0o755)

    for workflow, name, command in steps:
        attempts = tmp_path / "attempts"
        limits = tmp_path / "limits"
        attempts.unlink(missing_ok=True)
        limits.unlink(missing_ok=True)
        env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
                   ATTEMPTS=str(attempts), LIMITS=str(limits), FAILURES=str(failures))
        result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", command],
                                cwd=ROOT / "packages/kollabor-webui/frontend",
                                env=env, capture_output=True, text=True, timeout=5)
        assert attempts.read_text().count("attempt") == min(failures + 1, 3), (workflow, name)
        assert limits.exists() and limits.read_text().count("timeout") == min(failures + 1, 3), (workflow, name)
        assert result.returncode == (0 if failures < 3 else 1), (workflow, name, result.stderr)
        if failures == 3:
            assert "chromium" in (result.stdout + result.stderr).lower()
            assert "download" in (result.stdout + result.stderr).lower()
