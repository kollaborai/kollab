"""A signal ends the live proof also when Python drops the exception that it raises (#3623)."""

import signal
import subprocess
import sys
from pathlib import Path

import pytest

PROOF = Path(__file__).resolve().parents[1] / "live/m5/proof.py"

# Python drops an exception that is raised while it runs a finalizer. `subprocess.run` leaves such a moment behind each
# time, because `Popen` has a finalizer; here the signal always comes in one.
RUN = f"""
import importlib.util, signal, sys, threading

spec = importlib.util.spec_from_file_location("m5_proof", {str(PROOF)!r})
proof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proof)


class Finalizer:
    def __del__(self):
        signal.raise_signal(int(sys.argv[1]))


def late(handler, real=proof.on_signals):
    proof.on_signals = real
    signal.raise_signal(int(sys.argv[1]))  # just before the proof stops listening
    real(handler)


def prove():
    if sys.argv[2:] == ["late"]:
        proof.on_signals = late
        return
    Finalizer()
    print("went on", flush=True)
    threading.Event().wait(30)  # only ends a hang
    print("nothing ended it", flush=True)


def down():
    signal.raise_signal(int(sys.argv[1]))
    threading.Event().wait(1.5)  # a second ending would come in this time
    print("cleaned up", flush=True)


proof.prove, proof.down = prove, down
sys.exit(proof.main())
"""


def run(home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", RUN, *args],
        env={"HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_signal_that_python_drops_still_ends_the_proof(tmp_path, number):
    done = run(tmp_path, str(int(number)))

    assert done.stdout.splitlines() == ["went on", "cleaned up"], done.stderr
    assert done.returncode == 128 + number


def test_a_signal_just_before_the_cleanup_does_not_cut_it_short(tmp_path):
    done = run(tmp_path, str(int(signal.SIGTERM)), "late")

    assert done.stdout.splitlines() == ["cleaned up"], done.stderr
    assert done.returncode == 128 + signal.SIGTERM
