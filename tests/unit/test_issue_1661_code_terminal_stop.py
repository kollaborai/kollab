"""Issue #1661: ``stop all`` typed in a code terminal is a person's command.

The daemon hosts that shell, so ancestry alone made it look like an agent's.
These run a real shell: this test process plays the daemon, with a presence row.
"""

import asyncio
import json
import os
import sys
import time

import pytest

from kollabor.code_service import terminal

pytestmark = pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a Unix PTY")

PROBE = "from kollabor.cli import _cli_is_hub_agent_context as c; print('REFUSED=%s.' % c())"


def _presence(directory, pid):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pid}.json").write_text(
        json.dumps({"identity": f"a{pid}", "pid": pid, "last_heartbeat": time.time()})
    )


def _run_in_code_terminal(tmp_path, monkeypatch, command):
    """Type ``command`` into a new code terminal and return its output."""
    config = tmp_path / ".kollab"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SHELL", "/bin/sh")
    for var in ("KOLLAB_TOOL_SHELL", "KOLLAB_AGENT_PID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("kollabor_config.config_utils.get_config_directory", lambda: config)
    monkeypatch.setattr(terminal, "get_config_directory", lambda: config, raising=False)
    _presence(config / "hub" / "presence", os.getpid())

    async def run():
        session = terminal._spawn(str(tmp_path), 200, 24)
        try:
            session.write_input(f"{command}\n".encode())
            output = ""
            async with asyncio.timeout(30):
                seq = 0
                while "REFUSED=True." not in output and "REFUSED=False." not in output:
                    await session.wait_for_change(seq)
                    for number, text, _size in session.chunks_from(seq):
                        output += text
                        seq = number + 1
            return output
        finally:
            await session.destroy()

    return asyncio.run(run())


def _python(code):
    # The child needs the same HOME-based config directory as this process.
    return f'{sys.executable} -c "{code}"'


def test_a_person_in_a_code_terminal_is_not_agent_context(tmp_path, monkeypatch):
    output = _run_in_code_terminal(tmp_path, monkeypatch, _python(PROBE))

    assert "REFUSED=False." in output


def test_an_agent_started_in_a_code_terminal_is_still_refused(tmp_path, monkeypatch):
    agent = (
        "import json,os,pathlib,subprocess,sys,time;"
        "d=pathlib.Path(os.environ['HOME'])/'.kollab/hub/presence';"
        "(d/'inner.json').write_text(json.dumps({'identity':'inner','pid':os.getpid()}));"
        "subprocess.run([sys.executable,'-c',sys.argv[1]])"
    )
    command = f'{sys.executable} -c "{agent}" "{PROBE}"'

    output = _run_in_code_terminal(tmp_path, monkeypatch, command)

    assert "REFUSED=True." in output


def test_a_reused_pid_is_not_a_code_terminal(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal, "get_config_directory", lambda: tmp_path)
    terminal._mark_code_terminal(os.getpid())
    assert terminal.is_code_terminal(os.getpid())

    terminal._terminal_record(os.getpid()).write_text('{"start_token": "an older process"}')

    assert not terminal.is_code_terminal(os.getpid())
