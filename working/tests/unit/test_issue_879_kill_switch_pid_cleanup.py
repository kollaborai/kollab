"""Regression coverage for the F6 test's spawned tool cleanup (#879)."""

from __future__ import annotations

import ast
import inspect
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


def test_f6_cleanup_calls_the_pid_guard():
    tree = ast.parse(inspect.getsource(f6.test_b3_the_sweep_walks_the_tree_to_a_tool_with_an_unreadable_environment))
    finally_blocks = [node.finalbody for node in ast.walk(tree) if isinstance(node, ast.Try) and node.finalbody]

    guarded = any(
        isinstance(call.func, ast.Name) and call.func.id == "_kill_tool_if_same_process"
        for block in finally_blocks
        for statement in block
        for call in ast.walk(statement)
        if isinstance(call, ast.Call)
    )
    unguarded = any(
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "os"
        and call.func.attr == "kill"
        for block in finally_blocks
        for statement in block
        for call in ast.walk(statement)
        if isinstance(call, ast.Call)
    )

    assert guarded and not unguarded
