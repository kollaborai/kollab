"""Contracts for Android cache warming and transient build failures."""

import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def workflow():
    return yaml.load((ROOT / ".github/workflows/mobile.yml").read_text(), Loader=yaml.BaseLoader)


def test_schedule_warms_only_unsigned_android_without_uploads():
    data = workflow()
    assert data["on"]["schedule"] == [{"cron": "17 3 * * *"}]
    assert "pull_request" in data["on"]
    assert "workflow_dispatch" in data["on"]
    assert "workflow_call" in data["on"]
    assert "github.event_name != 'schedule'" in data["jobs"]["ios"]["if"]
    steps = data["jobs"]["android"]["steps"]
    signed = next(s for s in steps if s.get("name") == "Build signed Android AAB")
    assert "github.event_name != 'schedule'" in signed["if"]
    for name in ("Build unsigned Android AAB rehearsal", "Build unsigned Android APK rehearsal"):
        step = next(s for s in steps if s.get("name") == name)
        assert "github.event_name == 'schedule'" in step["if"]
        assert "scripts/ci/android-build-retry" in step["run"]
    for step in steps:
        if step.get("uses", "").startswith(("actions/upload-artifact@", "r0adkll/upload-google-play@")):
            assert "github.event_name != 'schedule'" in step["if"]
    assert "scripts/ci/android-build-retry" in signed["run"]
    java = next(s for s in steps if s.get("uses", "").startswith("actions/setup-java@"))
    assert java["with"]["cache"] == "gradle"
    cache = next(s for s in steps if s.get("uses", "").startswith("actions/cache@"))
    assert all(path in cache["with"]["path"] for path in ("~/.cargo/registry", "~/.cargo/git", "~/.npm"))


def test_build_retries_once_then_succeeds_and_propagates_exhaustion(tmp_path):
    cargo = tmp_path / "cargo"
    cargo.write_text(
        '#!/bin/sh\nn=0; [ ! -f "$COUNT" ] || n=$(cat "$COUNT")\n'
        'n=$((n + 1)); echo "$n" > "$COUNT"\n[ "$n" -ge "$SUCCEED_AT" ]\n'
    )
    cargo.chmod(0o755)
    sleep = tmp_path / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n")
    sleep.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "COUNT": str(tmp_path / "count")}
    script = ROOT / "scripts/ci/android-build-retry"
    for succeed_at, expected_code, expected_count in (("2", 0, "2"), ("9", 1, "3")):
        (tmp_path / "count").unlink(missing_ok=True)
        result = subprocess.run(["bash", str(script), "--aab"], env={**env, "SUCCEED_AT": succeed_at}, check=False)
        assert result.returncode == expected_code
        assert (tmp_path / "count").read_text().strip() == expected_count
