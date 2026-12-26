import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("existing,issue_failure", [(False, False), (True, False), (False, True)])
def test_failed_pr_gets_issue_or_fails_with_compare_link(tmp_path, existing, issue_failure):
    workflow = yaml.load((ROOT / ".github/workflows/readme-shots.yml").read_text(), Loader=yaml.BaseLoader)
    job = workflow["jobs"]["propose"]
    script = next(s["run"] for s in job["steps"] if s.get("name") == "Push a branch with the changed images")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "git").write_text('#!/bin/sh\n[ "$1" = diff ] && exit 1\nexit 0\n')
    (bindir / "gh").write_text("""#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
case "$1 $2" in
  "pr create") exit 1 ;;
  "label list") printf '%s\\n' 'documentation' 'status/ready-for-agent' ;;
  "issue list") if [ "$EXISTING" = 1 ]; then printf '42\\n'; fi ;;
  "issue create"|"issue comment") [ "$ISSUE_FAILURE" = 0 ] || exit 1; echo issue-url ;;
  *) exit 1 ;;
esac
""")
    for exe in bindir.iterdir():
        exe.chmod(0o755)
    shots = tmp_path / "readme-shots"
    shots.mkdir()
    (tmp_path / "docs/media").mkdir(parents=True)
    for name in ("hero-dark", "shot-acp-dark", "shot-apps-dark", "shot-mobile-dark", "shot-roster-dark"):
        (shots / f"{name}.webp").write_bytes(b"image")
    summary, calls = tmp_path / "summary", tmp_path / "calls"
    env = dict(
        os.environ,
        PATH=f"{bindir}:" + os.environ["PATH"],
        RUNNER_TEMP=str(tmp_path),
        SOURCE_REF="v1.2.3",
        GITHUB_RUN_ID="123",
        GITHUB_STEP_SUMMARY=str(summary),
        GITHUB_SERVER_URL="https://example.test",
        GITHUB_REPOSITORY="org/repo",
        CALLS=str(calls),
        EXISTING=str(int(existing)),
        ISSUE_FAILURE=str(int(issue_failure)),
    )
    script_path = tmp_path / "step.sh"
    script_path.write_text(script)
    result = subprocess.run(
        ["bash", "-e", str(script_path)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    link = "https://example.test/org/repo/compare/main...docs/readme-shots-v1.2.3-123?expand=1"
    output = result.stdout + result.stderr + (summary.read_text() if summary.exists() else "")
    assert link in output
    assert (result.returncode != 0) == issue_failure
    assert job["permissions"]["issues"] == "write"
    log = calls.read_text()
    assert ("issue comment 42" if existing else "issue create") in log
    if not existing:
        assert "--label documentation" in log and "--label status/ready-for-agent" in log
