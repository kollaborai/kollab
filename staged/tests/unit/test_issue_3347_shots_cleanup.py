"""The picture tools stop every process they started, also agents whose HOME is a folder inside theirs (#3347)."""

import importlib.util
from pathlib import Path

import pytest

psutil = pytest.importorskip("psutil")
SCRIPT = Path(__file__).parents[2] / "scripts/readme_shots/run.py"


class FakeProcess:
    def __init__(self, pid: int, home: str) -> None:
        self.pid = pid
        self.info = {"pid": pid, "environ": {"HOME": home}}
        self.ended = False

    def terminate(self) -> None:
        self.ended = True


def test_stops_agents_with_a_home_inside_the_throwaway_home(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("readme_shots_run_3347", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    homes = ["/shots/home", "/shots/home/.kollab-dev", "/shots/home-of-someone-else", "/shots", ""]
    processes = [FakeProcess(-1 - number, home) for number, home in enumerate(homes)]
    monkeypatch.setattr(psutil, "process_iter", lambda *_: processes)
    monkeypatch.setattr(psutil, "wait_procs", lambda procs, timeout: (procs, []))

    module.terminate_owned(Path("/shots/home"), [])

    assert [process.info["environ"]["HOME"] for process in processes if process.ended] == homes[:2]
