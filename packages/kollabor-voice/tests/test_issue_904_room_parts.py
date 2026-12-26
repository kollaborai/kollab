"""What a computer needs for a talk that another one hears and speaks (#904)."""

import json
import sys
from pathlib import Path

import pytest
from kollabor_voice import bootstrap, tools
from kollabor_voice.control import manifest


@pytest.fixture
def installed(monkeypatch):
    """ensure_runtime without packages: it leaves what a finished one leaves."""
    pins_seen = []

    def ensure_runtime(root, pins, imports, progress, *_, **__):
        import hashlib

        folder = root / "runtimes" / hashlib.sha256(json.dumps(pins).encode()).hexdigest()[:16]
        (folder / "bin").mkdir(parents=True)
        (folder / "bin/python").touch()
        (folder / "ready.json").write_text(json.dumps({"requirements": pins}))
        pins_seen.append(pins)
        return folder / "bin/python"

    monkeypatch.setattr(bootstrap, "ensure_runtime", ensure_runtime)
    return pins_seen


def test_a_room_needs_no_model_and_nothing_that_opens_a_sound_device():
    room = manifest()["room"]
    names = {pin.split("==")[0] for pin in room["runtime"]}
    assert not names & {"faster-whisper", "kokoro-onnx", "sounddevice", "pywebrtc-audio"}
    assert set(room["runtime"]) < set(manifest()["runtime"]), "the same versions as in all of voice"
    assert room["runtime_size"]["download"] < manifest()["runtime_size"]["download"]


def test_the_room_comes_alone_and_is_found_afterwards(tmp_path, installed):
    before = bootstrap.Setup(tmp_path, bootstrap.room_parts(tmp_path)).step(set())
    assert (before["downloaded"], before["total"], set(before["parts"])) == (0, 150_000_000, {"support"})
    assert bootstrap.room_python(tmp_path) is None
    bootstrap.bring(tmp_path, "room")
    assert installed == [manifest()["room"]["runtime"]]
    assert bootstrap.room_python(tmp_path).name == "python"
    after = bootstrap.Setup(tmp_path, bootstrap.room_parts(tmp_path)).step(set())
    assert after["downloaded"] == after["total"]
    assert bootstrap.prepared_runtime_python(tmp_path) is None, "that computer still does not hear or speak"


def test_a_computer_with_all_of_voice_needs_nothing_more(tmp_path, installed):
    bootstrap.ensure_runtime(tmp_path, manifest()["runtime"], "", None)
    here = bootstrap.Setup(tmp_path, bootstrap.room_parts(tmp_path)).step(set())
    assert here["downloaded"] == here["total"]
    assert bootstrap.room_python(tmp_path) == bootstrap.prepared_runtime_python(tmp_path)


@pytest.mark.parametrize(
    "system, machine, possible",
    [("darwin", "arm64", True), ("linux", "x86_64", True), ("linux", "aarch64", True), ("win32", "AMD64", False)],
)
def test_where_a_talk_can_take_place(monkeypatch, system, machine, possible):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(tools.platform, "machine", lambda: machine)
    assert tools.can_have_rooms() is possible


def test_a_failure_is_said_in_plain_words(tmp_path, monkeypatch, capsys):
    def ensure_runtime(*_, **__):
        raise RuntimeError("The disk of this computer is full. Make room, then try again.")

    monkeypatch.setattr(bootstrap, "ensure_runtime", ensure_runtime)
    with pytest.raises(SystemExit):
        bootstrap.bring(Path(tmp_path), "room")
    assert json.loads(capsys.readouterr().out)["error"].startswith("The disk of this computer is full.")
