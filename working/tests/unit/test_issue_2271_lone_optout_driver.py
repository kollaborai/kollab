"""The live lone-opt-out proof only passes on the expected refusal (#2271)."""

from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest


class FakeClient:
    def __init__(self, **kwargs):
        self.headers = {}

    def get(self, path, **kwargs):
        if path == "/health":
            return SimpleNamespace(json=lambda: {})
        if path.startswith("/sessions/"):
            return SimpleNamespace(
                json=lambda: {
                    "toolbar_actions": [{"id": "use_computer_network:home"}],
                    "summary": [
                        {"label": "Connection", "value": "Connected"},
                        {"label": "This Machine", "value": "Counts"},
                    ],
                }
            )
        return SimpleNamespace(json=lambda: {"summary": [{"label": "This Machine", "value": "Counts"}]})

    def post(self, path, **kwargs):
        if path == "/sessions":
            return SimpleNamespace(status_code=201, json=lambda: {"id": "s1"})
        if "no_count" in path:
            return SimpleNamespace(json=lambda: {"ok": False, "message": "internal server failure"})
        if "use_computer_network" in path:
            return SimpleNamespace(json=lambda: {"ok": True, "message": "Joined fake-network"})
        return SimpleNamespace(json=lambda: {"ok": True})


def test_internal_error_is_not_reported_as_a_refusal(monkeypatch, capsys, tmp_path):
    token_dir = tmp_path / ".kollab"
    token_dir.mkdir()
    (token_dir / "engine.token").write_text("probe-token")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(httpx, "Client", FakeClient)

    driver = Path(__file__).resolve().parents[1] / "live" / "lone-optout" / "driver.py"
    with pytest.raises(SystemExit) as exit_result:
        runpy.run_path(str(driver))

    assert exit_result.value.code == 1, "driver accepted an internal error as an opt-out refusal"
    output = capsys.readouterr().out
    assert "internal server failure" in output
    assert "lone opt-out refused FAIL" in output
    assert "one-click join after it PASS" in output
