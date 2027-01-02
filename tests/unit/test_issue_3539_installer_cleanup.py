"""Regression coverage for installer test cleanup on an outer timeout."""

import importlib.util
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "installer_verification", Path(__file__).with_name("test_install_script_verification.py")
)
installer_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer_tests)


def test_outer_timeout_cleans_version_process_group(tmp_path, monkeypatch):
    pid_file = tmp_path / "observed.pid"
    original_write = installer_tests._write_executable
    original_popen = subprocess.Popen

    def record_pid(path, content):
        return original_write(path, content.replace("trap '' TERM\n", f'trap "" TERM\necho $$ > "{pid_file}"\n', 1))

    class TimeoutAfterStart:
        def __init__(self, process):
            self.process = process

        def __getattr__(self, name):
            return getattr(self.process, name)

        def communicate(self, *args, **kwargs):
            if kwargs.get("timeout") is not None:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if pid_file.exists() and pid_file.read_text():
                        break
                    time.sleep(0.01)
                assert pid_file.exists() and pid_file.read_text(), "version command PID file remained empty"
                raise subprocess.TimeoutExpired(self.args, kwargs["timeout"])
            return self.process.communicate(*args, **kwargs)

    def popen(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        return TimeoutAfterStart(process) if kwargs.get("start_new_session") else process

    monkeypatch.setattr(installer_tests, "_write_executable", record_pid)
    monkeypatch.setattr(installer_tests.subprocess, "Popen", popen)
    pid = None
    try:
        with pytest.raises(pytest.fail.Exception, match="version verification hung"):
            installer_tests.test_timeout_kills_a_version_command_that_ignores_term(tmp_path)
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 5
        while True:
            state = subprocess.run(
                ["/bin/ps", "-o", "stat=", "-p", str(pid)],
                capture_output=True, text=True, check=False,
            ).stdout.strip()
            if not state or state.startswith("Z") or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert not state or state.startswith("Z"), f"version command still running: {state}"
    finally:
        pid_text = pid_file.read_text() if pid_file.exists() else ""
        if pid_text:
            try:
                os.killpg(int(pid_text), signal.SIGKILL)
            except ProcessLookupError:
                pass
