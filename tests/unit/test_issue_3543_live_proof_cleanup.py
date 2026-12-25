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
    numbers = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGALRM)
    kept = {number: signal.getsignal(number) for number in numbers}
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
    log, docker = tmp_path / "log", tmp_path / "docker"
    for pipe in ("up", "go"):
        os.mkfifo(tmp_path / pipe)
    # A stand-in for docker. It tells this test when the second container is up (the proof then waits for a file that
    # does not come here), and it stops in the middle of the cleanup until the test lets it go on.
    docker.write_text(f"""#!/bin/sh
cd "{tmp_path}"
case "$1 $5" in "run m5-openai") echo up > up ;; esac
if [ "$1" = rm ] && grep -q "^run" log; then echo rm > up; read -r _ < go; fi
echo "$1 $2" >> log
""")
    docker.chmod(0o755)
    said, go = (os.open(tmp_path / pipe, os.O_RDWR) for pipe in ("up", "go"))
    run = subprocess.Popen(
        [sys.executable, str(PROOF), "--no-build"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )
    try:
        for step in (b"up\n", b"rm\n"):  # once while it runs, and once more while it takes the containers away
            assert select.select([said], [], [], 120)[0], f"the proof never came to {step!r}"  # only ends a hang
            assert os.read(said, 3) == step
            run.send_signal(number)
        os.write(go, b"\n")
        assert run.wait(timeout=120) == 128 + number
    finally:
        os.close(said)
        os.close(go)
        run.kill()
        run.wait()
    assert log.read_text().splitlines()[-2:] == ["rm -f", "network rm"]
