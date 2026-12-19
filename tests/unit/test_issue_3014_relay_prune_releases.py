"""autoupdate.sh --prune keeps the newest releases and any release still in use (#3014)."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/relay/autoupdate.sh"


def _run(tmp_path, names, unit_text="", keep="3"):
    home = tmp_path / "relay"
    releases = home / "releases"
    for name in names:
        (releases / name).mkdir(parents=True)
        (releases / name / "marker").write_text(name)
    unit = tmp_path / "kollab-test.service"
    unit.write_text(unit_text)
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    flock = (
        stub_bin / "flock"
    )  # macOS has no flock; the prune step does not need the lock
    flock.write_text("#!/bin/sh\nexit 0\n")
    flock.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
        RELAY_HOME=str(home),
        UNIT_GLOBS=str(unit),
        KEEP_RELEASES=keep,
    )
    done = subprocess.run(
        ["/bin/bash", str(SCRIPT), "--prune"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return sorted(p.name for p in releases.iterdir())


NAMES = [
    "20260927-v1",
    "20260928-789c657",
    "20261101-000000-pypi-0.20.0",
    "20261102-000000-pypi-0.21.0",
    "20261103-000000-pypi-0.22.0",
    "20261104-000000-pypi-0.23.0",
]


def test_keeps_only_the_newest_three(tmp_path):
    assert _run(tmp_path, NAMES) == NAMES[-3:]


def test_keeps_a_release_a_unit_points_at(tmp_path):
    unit = "WorkingDirectory=/h/.local/share/kollab-relay/releases/20260928-789c657\n"
    assert _run(tmp_path, NAMES, unit) == [NAMES[1], *NAMES[-3:]]


def test_fewer_releases_than_the_limit_removes_nothing(tmp_path):
    assert _run(tmp_path, NAMES[:2]) == NAMES[:2]
