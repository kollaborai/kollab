"""The process lifecycle tests must wait for PID contents, not just creation."""

import importlib.util
import json
import os
import signal
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_test(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("case", ["server", "service"])
def test_pid_written_after_file_creation(tmp_path, monkeypatch, case):
    original_write = Path.write_text
    original_popen = subprocess.Popen
    processes = []

    def delayed_write(path, data, *args, **kwargs):
        if case == "server" and path.name == "srv.py":
            original = f'open({str(tmp_path / "pid")!r}, "w").write(str(os.getpid()))'
            replacement = (
                f'pid_file = open({str(tmp_path / "pid")!r}, "w"); '
                '__import__("time").sleep(0.5); pid_file.write(str(os.getpid())); pid_file.close()'
            )
            assert original in data
            data = data.replace(original, replacement)
        elif case == "service" and path.name == "kollab-plugin.json":
            config = json.loads(data)
            command = config["services"]["worker"]["command"]
            original = f"open({str(tmp_path / 'grandchild.pid')!r},'w').write(str(p.pid))"
            replacement = (
                f"__import__('pathlib').Path({str(tmp_path / 'tracked')!r})"
                ".write_text(str(__import__('os').getpid()) + ' ' + str(p.pid)); "
                f"pid_file=open({str(tmp_path / 'grandchild.pid')!r},'w'); "
                "time.sleep(0.5); pid_file.write(str(p.pid)); pid_file.close()"
            )
            assert original in command[-1]
            command[-1] = command[-1].replace(original, replacement)
            data = json.dumps(config)
        return original_write(path, data, *args, **kwargs)

    def track_process(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(Path, "write_text", delayed_write)
    monkeypatch.setattr(subprocess, "Popen", track_process)
    try:
        if case == "server":
            module = load_test(ROOT / "packages/kollabor-engine/tests/test_voice_livekit_runtime.py")
            module.test_server_dies_with_engine_even_when_engine_is_killed(tmp_path)
        else:
            module = load_test(ROOT / "tests/unit/plugins/test_service_stop.py")
            module.test_stop_kills_group_after_leader_exits(tmp_path, monkeypatch)
    finally:
        tracked = tmp_path / "tracked"
        if tracked.exists():
            for pid in tracked.read_text().split():
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()
