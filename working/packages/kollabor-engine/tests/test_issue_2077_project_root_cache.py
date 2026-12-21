"""Regression for cached Hub project-root discovery."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

from kollabor_engine import hub_bridge


def test_current_project_root_runs_git_once_per_context(monkeypatch):
    calls = []
    monkeypatch.delenv("KOLLAB_PROJECT_ROOT", raising=False)
    resolver = getattr(hub_bridge, "_resolve_project_root", None)
    if resolver is not None:
        resolver.cache_clear()

    def resolve(*_args, **_kwargs):
        calls.append(True)
        return SimpleNamespace(returncode=0, stdout="/tmp/project\n")

    monkeypatch.setattr(subprocess, "run", resolve)
    try:
        # The resolver resolves links, and macOS links /tmp to /private/tmp.
        expected = Path("/tmp/project").resolve()
        assert hub_bridge._current_project_root() == expected
        assert hub_bridge._current_project_root() == expected
    finally:
        if resolver is not None:
            resolver.cache_clear()

    assert len(calls) == 1
