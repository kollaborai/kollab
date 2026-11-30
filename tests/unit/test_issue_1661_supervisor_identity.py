"""Issue #1661: a code-terminal supervisor counts only when the Hub daemon that hosts it started it.

The stop-all exemption for a person's code terminal accepted any argv element that named the supervisor script.
A caller that merely carried that path, or a supervisor some other process started, was then classified as an
operator. Each test runs a real caller on a real PTY under a real process chain, with the test process as the
Hub presence host.
"""

import json
import os
import pty
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

from kollabor.code_service import terminal

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux code-terminal supervisor"
)

SUPERVISOR = os.path.join(os.path.dirname(terminal.__file__), "_terminal_supervisor.py")
TIMEOUT = 30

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

# Stands in for a process that is not a Hub daemon and starts a supervisor itself.
INTERMEDIATE = """
import subprocess
import sys

supervisor, ready_fd = sys.argv[1], int(sys.argv[2])
sys.exit(subprocess.call(
    [sys.executable, "-I", supervisor, str(ready_fd), "/bin/sh"], pass_fds=(ready_fd,)
))
"""

# An agent daemon started inside a code terminal: it records its own presence, then runs a markerless child.
AGENT = """
import json
import os
import subprocess
import sys
import time
from pathlib import Path

caller, config, paths, result = sys.argv[1:5]
presence = Path(config, "hub", "presence")
(presence / "agent.json").write_text(json.dumps({
    "identity": "agent",
    "agent_id": "agent-id",
    "pid": os.getpid(),
    "last_heartbeat": time.time(),
    "socket_path": str(presence / "agent.sock"),
}))
sys.exit(subprocess.call([sys.executable, caller, result, config, paths]))
"""


def _fixture(tmp_path):
    """Config with a Hub presence record for this test process, the caller script and its sys.path."""
    config = tmp_path / "config"
    presence_dir = config / "hub" / "presence"
    presence_dir.mkdir(parents=True)
    (presence_dir / "daemon.json").write_text(
        json.dumps({
            "identity": "daemon",
            "agent_id": "daemon-id",
            "pid": os.getpid(),
            "last_heartbeat": time.time(),
            "socket_path": str(presence_dir / "daemon.sock"),
        })
    )
    caller = tmp_path / "caller.py"
    caller.write_text(CALLER)
    paths = tmp_path / "paths.json"
    paths.write_text(json.dumps(sys.path))
    return config, caller, paths, tmp_path / "result.txt"


def _env(home):
    return {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "KOLLAB_NO_KEYRING": "1"}


def _typed_caller(caller, result, config, paths):
    """The shell line a terminal user would type: run the caller, then leave the shell."""
    words = [sys.executable, str(caller), str(result), str(config), str(paths)]
    return (shlex.join(words) + "; exit\n").encode()


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_argv_that_names_the_supervisor_does_not_exempt_a_tty_caller(tmp_path):
    config, caller, paths, result = _fixture(tmp_path)
    log = tmp_path / "caller.log"
    master, slave = pty.openpty()
    try:
        with log.open("wb") as sink:
            proc = subprocess.Popen(
                [sys.executable, str(caller), str(result), str(config), str(paths), SUPERVISOR],
                stdin=slave,
                stdout=sink,
                stderr=sink,
                env=_env(tmp_path),
            )
        os.close(slave)
        slave = None
        try:
            assert proc.wait(timeout=TIMEOUT) == 0, log.read_text(errors="replace")
        finally:
            _stop(proc)
        assert result.exists(), log.read_text(errors="replace")
        # The caller is a markerless TTY process under the Hub host, not below a code terminal.
        assert result.read_text() == "True"
    finally:
        if slave is not None:
            os.close(slave)
        os.close(master)


def test_supervisor_started_by_another_process_does_not_exempt_its_shell(tmp_path):
    config, caller, paths, result = _fixture(tmp_path)
    log = tmp_path / "host.log"
    master, slave = pty.openpty()
    ready_read, ready_write = os.pipe()
    host = None
    try:
        with log.open("wb") as sink:
            host = subprocess.Popen(
                [sys.executable, "-c", INTERMEDIATE, SUPERVISOR, str(ready_write)],
                stdin=slave,
                stdout=sink,
                stderr=sink,
                env=_env(tmp_path),
                pass_fds=(ready_write,),
            )
        os.close(ready_write)
        os.close(slave)
        slave = None
        os.write(master, _typed_caller(caller, result, config, paths))
        try:
            assert host.wait(timeout=TIMEOUT) == 0, log.read_text(errors="replace")
        finally:
            _stop(host)
        assert result.exists(), log.read_text(errors="replace")
        # The supervisor's parent is not the Hub host, so the shell is not an operator shell.
        assert result.read_text() == "True"
    finally:
        if host is not None:
            _stop(host)
        os.close(ready_read)
        if slave is not None:
            os.close(slave)
        os.close(master)


def test_a_supervisor_the_hub_host_started_is_still_an_operator_shell(tmp_path):
    config, caller, paths, result = _fixture(tmp_path)
    log = tmp_path / "supervisor.log"
    master, slave = pty.openpty()
    ready_read, ready_write = os.pipe()
    supervisor = None
    try:
        with log.open("wb") as sink:
            supervisor = subprocess.Popen(
                [sys.executable, "-I", SUPERVISOR, str(ready_write), "/bin/sh"],
                stdin=slave,
                stdout=sink,
                stderr=sink,
                env=_env(tmp_path),
                pass_fds=(ready_write,),
            )
        os.close(ready_write)
        os.close(slave)
        slave = None
        os.write(master, _typed_caller(caller, result, config, paths))
        try:
            supervisor.wait(timeout=TIMEOUT)
        finally:
            _stop(supervisor)
        assert result.exists(), log.read_text(errors="replace")
        # The test process hosts this supervisor, so the shell is an operator shell.
        assert result.read_text() == "False"
    finally:
        if supervisor is not None:
            _stop(supervisor)
        os.close(ready_read)
        if slave is not None:
            os.close(slave)
        os.close(master)


def test_an_agent_running_inside_a_code_terminal_is_not_an_operator(tmp_path):
    config, caller, paths, result = _fixture(tmp_path)
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT)
    log = tmp_path / "supervisor.log"
    master, slave = pty.openpty()
    ready_read, ready_write = os.pipe()
    supervisor = None
    try:
        with log.open("wb") as sink:
            supervisor = subprocess.Popen(
                [sys.executable, "-I", SUPERVISOR, str(ready_write), "/bin/sh"],
                stdin=slave,
                stdout=sink,
                stderr=sink,
                env=_env(tmp_path),
                pass_fds=(ready_write,),
            )
        os.close(ready_write)
        os.close(slave)
        slave = None
        words = [sys.executable, str(agent), str(caller), str(config), str(paths), str(result)]
        os.write(master, (shlex.join(words) + "; exit\n").encode())
        try:
            supervisor.wait(timeout=TIMEOUT)
        finally:
            _stop(supervisor)
        assert result.exists(), log.read_text(errors="replace")
        # The agent's presence sits between this command and the code terminal, so the shell is not an operator's.
        assert result.read_text() == "True"
    finally:
        if supervisor is not None:
            _stop(supervisor)
        os.close(ready_read)
        if slave is not None:
            os.close(slave)
        os.close(master)
