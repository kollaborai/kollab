"""Exercise the disk-image command from the actual release workflow."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "failures,expected_attempts,success",
    [(0, 1, True), (1, 2, True), (2, 3, True), (3, 3, False)],
)
def test_dmg_creation_retries_in_shared_packaging_step(
    tmp_path, failures, expected_attempts, success
):
    workflow = yaml.safe_load((ROOT / ".github/workflows/binaries.yml").read_text())
    steps = workflow["jobs"]["desktop"]["steps"]
    step = next(
        item for item in steps if item.get("name") == "Package unsigned desktop assets"
    )
    assert "if" not in step
    script = step["run"].split('ln -s /Applications "$staging/Applications"\n', 1)[1]
    script = script.split("# The hosted runner is discarded", 1)[0]

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    hdiutil = bin_dir / "hdiutil"
    hdiutil.write_text(
        "#!/bin/bash\n"
        'echo "$*" >> "$CALLS"\n'
        'count=$(wc -l < "$CALLS")\n'
        'if [ "$count" -le "$FAILURES" ]; then\n'
        '  echo "hdiutil: create failed - Resource busy" >&2\n'
        "  exit 23\n"
        "fi\n"
    )
    hdiutil.chmod(0o755)
    sleep = bin_dir / "sleep"
    sleep.write_text('#!/bin/bash\necho "$*" >> "$SLEEPS"\n')
    sleep.chmod(0o755)
    calls = tmp_path / "calls"
    sleeps = tmp_path / "sleeps"
    env = os.environ | {
        "PATH": f'{bin_dir}:{os.environ["PATH"]}',
        "CALLS": str(calls),
        "SLEEPS": str(sleeps),
        "FAILURES": str(failures),
        "APP_NAME": "Kollab Nightly",
        "staging": "/tmp/staging with spaces",
        "base": "release test",
    }
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is success
    if not success:
        assert result.returncode == 23
        assert "hdiutil: create failed - Resource busy" in result.stderr
    assert (
        calls.read_text().splitlines()
        == [
            "create -volname Kollab Nightly -srcfolder /tmp/staging with spaces "
            "-ov -format UDZO dist/desktop/release test.dmg"
        ]
        * expected_attempts
    )
    assert (
        len(sleeps.read_text().splitlines() if sleeps.exists() else [])
        == expected_attempts - 1
    )
