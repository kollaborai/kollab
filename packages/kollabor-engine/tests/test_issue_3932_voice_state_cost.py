"""#3932: the page asks for the state of voice every second. That must not read the models, which are 4.5 GB."""

import asyncio
import hashlib
from collections import namedtuple

import pytest
from kollabor_engine import voice_setup
from kollabor_engine.voice_setup import VoiceSetup

MODEL = b"all that a model knows"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """The voice setup of a Mac. Voice needs one small model here."""
    monkeypatch.setattr(voice_setup, "apple_silicon", lambda: True)
    monkeypatch.setattr(voice_setup, "offline", lambda: False)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    file = {"name": "model.bin", "size": len(MODEL), "sha256": hashlib.sha256(MODEL).hexdigest()}
    bundle = {
        "revision": "pinned", "base_url": "https://example.invalid/", "hf_cache": "a-model/pinned", "files": [file]
    }
    setup = VoiceSetup(lambda _progress: None, tmp_path / "voice")
    setup._parts = lambda _preferences: {"hearing": (None, {"model": bundle})}
    return setup


def put(path, content=MODEL):
    path.parent.mkdir(parents=True)
    path.write_bytes(content)


async def test_the_state_of_voice_comes_without_reading_a_model(setup, monkeypatch):
    put(setup.root / "models/model/pinned/model.bin")

    def read(*_):
        raise AssertionError("a model was read")

    monkeypatch.setattr(hashlib, "file_digest", read)
    said = await setup.status()
    assert (said["state"], said["downloaded"], said["total"]) == ("ready", len(MODEL), len(MODEL))


async def test_a_look_at_the_state_changes_no_file(setup, tmp_path):
    put(tmp_path / "hub/a-model/pinned/model.bin")
    said = await setup.status()
    assert (said["state"], said["downloaded"]) == ("ready", len(MODEL))
    assert not setup.root.exists(), "only a setup takes the model over from the Hugging Face folder"


async def test_a_setup_still_finds_a_damaged_model_of_the_right_size(setup, monkeypatch):
    put(setup.root / "models/model/pinned/model.bin", b"?" * len(MODEL))
    full = namedtuple("Usage", "total used free")(0, 0, 0)
    monkeypatch.setattr(voice_setup.shutil, "disk_usage", lambda _: full)
    await setup.start()
    async with asyncio.timeout(5):
        while (said := await setup.status())["state"] == "running":
            await asyncio.sleep(0.005)
    assert (said["problem"]["kind"], said["problem"]["needed"]) == ("space", len(MODEL))
