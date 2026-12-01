"""An agent daemon cannot gain operator stop-all through a code-terminal PTY."""

import json
import os
import pty
import select
import shlex
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux code-terminal supervisor"
)

CALLER = """
import json
import sys
from pathlib import Path

result, config_dir, paths_file = sys.argv[1:4]
sys.path[:0] = json.loads(Path(paths_file).read_text())
from kollabor_config import config_utils
from plugins.hub import presence
config_utils.get_config_directory = lambda: Path(config_dir)
config_utils.IS_WINDOWS = False
presence.all_presence_dirs = lambda **_kwargs: [Path(config_dir, "hub", "presence")]
from kollabor.cli import _cli_is_hub_agent_context
Path(result).write_text(repr(_cli_is_hub_agent_context()))
"""

AGENT_HOST = """
import json, os, subprocess, sys, time
from pathlib import Path
config, supervisor, ready_fd = sys.argv[1:]
presence = Path(config, "hub", "presence")
(presence / "agent.json").write_text(json.dumps({
    "identity": "agent", "agent_id": "agent-id", "pid": os.getpid(),
    "last_heartbeat": time.time(), "socket_path": str(presence / "agent.sock"),
}))
child = subprocess.Popen(
    [sys.executable, "-I", supervisor, ready_fd, "/bin/sh"],
    pass_fds=(int(ready_fd),),
)
child.wait()
"""


def test_agent_host_driving_terminal_is_still_agent_context(tmp_path):
    config = tmp_path / "config"
    presence = config / "hub" / "presence"
    presence.mkdir(parents=True)
    caller = tmp_path / "caller.py"
    caller.write_text(CALLER)
    paths = tmp_path / "paths.json"
    paths.write_text(json.dumps(sys.path))
    result = tmp_path / "result.txt"
    host = tmp_path / "agent_host.py"
    host.write_text(AGENT_HOST)
    supervisor = os.path.join(
        os.path.dirname(__import__("kollabor.code_service.terminal", fromlist=["x"]).__file__),
        "_terminal_supervisor.py",
    )
    master, slave = pty.openpty()
    ready_read, ready_write = os.pipe()
    process = None
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(tmp_path),
        "KOLLAB_NO_KEYRING": "1",
    }
    try:
        process = subprocess.Popen(
            [sys.executable, str(host), str(config), supervisor, str(ready_write)],
            stdin=slave,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            pass_fds=(ready_write,),
        )
        os.close(ready_write)
        os.close(slave)
        slave = None
        assert select.select([ready_read], [], [], 5)[0]
        assert os.read(ready_read, 64).strip().isdigit()
        command = shlex.join([sys.executable, str(caller), str(result), str(config), str(paths)])
        os.write(master, (command + "; exit\n").encode())
        assert process.wait(timeout=30) == 0
        assert result.read_text() == "True"
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        os.close(ready_read)
        if slave is not None:
            os.close(slave)
        os.close(master)
