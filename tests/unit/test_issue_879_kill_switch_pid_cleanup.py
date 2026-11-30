"""Regression coverage for the F6 test's spawned tool cleanup (#879)."""

from __future__ import annotations

import os

import psutil

from tests.unit import test_kill_switch_f6 as f6


def test_cleanup_does_not_signal_a_reused_tool_pid(monkeypatch):
    class ReusedProcess:
        def create_time(self):
            return 20.0

    signals = []
    monkeypatch.setattr(psutil, "Process", lambda _pid: ReusedProcess())
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))

    assert f6._kill_tool_if_same_process(1234, 10.0) is False
    assert signals == []


def test_cleanup_signals_the_original_tool_pid(monkeypatch):
    class OriginalProcess:
        def create_time(self):
            return 10.0

    signals = []
    monkeypatch.setattr(psutil, "Process", lambda _pid: OriginalProcess())
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))

    assert f6._kill_tool_if_same_process(1234, 10.0) is True
    assert signals == [(1234, 9)]
