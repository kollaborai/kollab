"""A stopped process that is already gone never takes the children of an older process with its pid (#4031).

Windows gives a pid out again, and an orphan keeps its dead parent's pid. Without the parent's start
time, that number proves nothing: the orphan can belong to any program of this user.
"""

import os
import subprocess
import sys
import textwrap

import pytest

from kollabor_config import proc_ctl
from plugins.hub import network_halt as nh

AGENT, TOOL, STRANGER, ITS_CHILD = 500, 501, 900, 901
PARENT_EXITS = textwrap.dedent("""
    import subprocess, sys
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.DEVNULL)
    print(child.pid, flush=True)
    """)


def _table(monkeypatch, rows):
    """pid -> (parent pid, creation time), as a Toolhelp snapshot lists them."""
    table = {pid: (ppid, created, "x") for pid, (ppid, created) in rows.items()}
    monkeypatch.setattr(proc_ctl, "process_table", lambda: table)


def test_a_root_that_is_gone_brings_no_children(monkeypatch):
    _table(monkeypatch, {STRANGER: (AGENT, 10), ITS_CHILD: (STRANGER, 20)})
    assert proc_ctl._win_tree_members(AGENT, set(), None) == [(AGENT, None)]


def test_a_live_root_still_brings_its_own_children(monkeypatch):
    _table(monkeypatch, {AGENT: (1, 100), TOOL: (AGENT, 110), STRANGER: (AGENT, 10)})
    assert proc_ctl._win_tree_members(AGENT, set(), 100) == [(TOOL, 110), (AGENT, 100)]


def test_a_protected_root_is_left_alone(monkeypatch):
    _table(monkeypatch, {})
    assert proc_ctl._win_tree_members(AGENT, {AGENT}, None) == []


def _swept(tree):
    agent = nh.Proc(AGENT, 1, ["kollab"], {}, "/work", "/venv/bin/kollab")
    return {
        p.pid
        for p in nh.select_sweep(
            [agent], install=nh.Install(prefix="/venv"), scopes=["machine"], agent_pids=[AGENT], tree=tree
        )
    }


def test_the_sweep_does_not_follow_an_agent_that_exited_before_the_tree_was_read():
    assert _swept({STRANGER: (AGENT, 0, 0), ITS_CHILD: (STRANGER, 0, 0)}) == {AGENT}


def test_the_sweep_still_follows_an_agent_that_runs():
    assert _swept({AGENT: (1, 0, 0), TOOL: (AGENT, 0, 0), 502: (TOOL, 0, 0)}) == {AGENT, TOOL, 502}


@pytest.mark.skipif(os.name != "nt", reason="Windows pids and handles")
def test_on_windows_an_orphan_survives_the_stop_of_its_dead_parents_pid():
    parent = subprocess.Popen([sys.executable, "-c", PARENT_EXITS], stdout=subprocess.PIPE, text=True)
    orphan = int(parent.stdout.readline())
    try:
        parent.communicate(timeout=30)
        parent._handle.Close()  # the last handle: from here on Windows may give the pid out again
        assert proc_ctl.process_created(parent.pid) is None
        proc_ctl.kill_tree(parent.pid, proc_ctl.HARD)
        assert proc_ctl.pid_alive(orphan)
    finally:
        proc_ctl.kill(orphan)
