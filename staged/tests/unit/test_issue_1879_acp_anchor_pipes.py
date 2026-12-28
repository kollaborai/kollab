"""The ACP launcher's anchor lets go of the adapter's output pipes before it starts (#1879).

The launcher forks an anchor, then execs the adapter. The anchor inherited the
adapter's stdout and stderr. When the exec fails the launcher exits at once, but
until the anchor's own interpreter has started and pointed those at /dev/null,
kollab never sees end-of-file: startup cleanup gives up after a second and the
pipe transport is left open.
"""

import asyncio
import os

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner

# Holds the anchor's interpreter at startup until the test creates the release
# file (30 s at most). The launcher carries the owner token and the anchor does
# not, so only the anchor waits.
HOLD = """
import os, time
release = os.environ.get("ANCHOR_RELEASE")
if release and "KOLLAB_ACP_OWNER_TOKEN" not in os.environ:
    deadline = time.monotonic() + 30
    while not os.path.exists(release) and time.monotonic() < deadline:
        time.sleep(0.01)
"""


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="POSIX launcher only")
@pytest.mark.asyncio
async def test_a_failed_exec_reaches_end_of_file_while_the_anchor_is_still_starting(tmp_path):
    bad = tmp_path / "not-a-program"
    bad.write_bytes(b"\x00\x01\x02 not an executable")
    bad.chmod(0o755)
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(HOLD)
    release = tmp_path / "release"
    env = {"PYTHONPATH": str(site), "ANCHOR_RELEASE": str(release)}
    runner = ACPRunner(
        ACPProfile("bad", (str(bad),), cwd=str(tmp_path), env=env), persist_profile_resolution=False
    )
    try:
        with pytest.raises(OSError, match="Exec format error"):
            await runner._start_process()
        process = runner._process
        # The launcher has exited; nothing of ours may still hold the pipes.
        await asyncio.wait_for(asyncio.gather(process.stdout.read(), process.stderr.read()), timeout=5)
    finally:
        release.touch()
        await runner._terminate_process()
