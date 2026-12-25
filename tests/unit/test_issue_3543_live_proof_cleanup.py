"""The live proof of the shared login takes its containers away, however it ends (#3543). Nothing here needs Docker."""

import importlib.util
import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

PROOF = Path(__file__).resolve().parents[1] / "live/m5/proof.py"
TAKE_AWAY = [("docker", "rm"), ("docker", "network")]


@pytest.fixture
def proof(monkeypatch, tmp_path):
    """The script, with every command it runs written down instead."""
    monkeypatch.setenv("HOME", str(tmp_path))  # it makes its work folder there when it loads
    monkeypatch.setattr(sys, "argv", ["proof.py", "--no-build"])
    spec = importlib.util.spec_from_file_location("m5_proof", PROOF)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.calls = []
    monkeypatch.setattr(module, "run", lambda *args, **_: module.calls.append(args) or "")
    monkeypatch.setattr(module, "until", lambda *_, **__: True)
    monkeypatch.setattr(module, "leaks", lambda: None)
    kept = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGHUP)}
    yield module
    for number, handler in kept.items():
        signal.signal(number, handler)


def test_every_container_ends_by_itself(proof):
    proof.start()
    commands = [args[args.index(proof.IMAGE) + 1:] for args in proof.calls if args[:2] == ("docker", "run")]
    assert len(commands) == len(proof.IPS)
    for program, seconds, *command in commands:
        assert program == "timeout" and int(seconds) >= 3600 and command


@pytest.mark.parametrize("ends_with", [None, RuntimeError, KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("keep", [False, True])
def test_the_containers_go_when_the_run_ends(proof, monkeypatch, ends_with, keep):
    def scenario():
        proof.calls.clear()
        if ends_with:
            raise ends_with

    monkeypatch.setattr(proof, "scenario", scenario)
    if keep:
        sys.argv.append("--keep")
    if ends_with in (None, RuntimeError):  # a broken step is a failed row, and the proof goes on to its end
        proof.main()
    else:
        with pytest.raises(ends_with):
            proof.main()
    assert [args[:2] for args in proof.calls] == ([] if keep else TAKE_AWAY)


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_run_that_is_ended_from_outside_takes_them_away(tmp_path, number):
    log, docker, up = tmp_path / "log", tmp_path / "docker", tmp_path / "up"
    os.mkfifo(up)
    # After the container named m5-openai the proof waits for a file, which does not come here. It tells this test so.
    docker.write_text(
        f'#!/bin/sh\necho "$1 $2" >> "{log}"\n[ "$1" = run ] && [ "$5" = m5-openai ] && echo up > "{up}"\nexit 0\n'
    )
    docker.chmod(0o755)
    said = os.open(up, os.O_RDWR)
    run = subprocess.Popen(
        [sys.executable, str(PROOF), "--no-build"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )
    try:
        assert select.select([said], [], [], 120)[0], "the proof never started its containers"  # only ends a hang
        run.send_signal(number)
        assert run.wait(timeout=120) != 0
    finally:
        os.close(said)
        run.kill()
        run.wait()
    assert log.read_text().splitlines()[-2:] == ["rm -f", "network rm"]
