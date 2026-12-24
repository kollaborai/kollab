"""Regression coverage for cleanup when a relay child exits unsuccessfully."""

import io
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

spec = spec_from_file_location("relay_selfhost_test_target", Path(__file__).with_name("test_relay_selfhost.py"))
assert spec is not None and spec.loader is not None
relay_selfhost = module_from_spec(spec)
spec.loader.exec_module(relay_selfhost)


class FailedProcess:
    def __init__(self):
        self.stdout = io.BytesIO()

    def send_signal(self, _signal):
        pass

    def wait(self, timeout):
        return 1


def test_real_command_closes_stdout_when_child_exit_assertion_fails(tmp_path, monkeypatch):
    process = FailedProcess()
    monkeypatch.setattr(relay_selfhost.subprocess, "Popen", lambda *args, **kwargs: process)

    def fail_readiness(*_args, **_kwargs):
        raise RuntimeError("simulated test failure")

    monkeypatch.setattr(relay_selfhost, "_read_until", fail_readiness)

    with pytest.raises(AssertionError):
        relay_selfhost.test_the_real_command_serves_and_a_restart_keeps_the_identity(tmp_path)

    assert process.stdout.closed
