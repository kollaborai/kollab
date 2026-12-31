"""#3932: the voice service compares the content of a model when it loads it. The start before that must not."""

import hashlib

import pytest
from kollabor_voice import bootstrap

MODEL = b"all that a model knows"


@pytest.fixture
def voice(tmp_path, monkeypatch):
    """A voice folder with its packages. put() lays a model into it."""
    size = {"download": 1, "installed": 1}
    packages = {"runtime": ["a-package"], "runtime_imports": ["a_package"], "runtime_size": size}
    file = {"name": "model.bin", "size": len(MODEL), "sha256": hashlib.sha256(MODEL).hexdigest()}
    bundle = {"revision": "pinned", "base_url": "https://example.invalid/", "files": [file]}
    parts = {"support": (packages, {}), "hearing": (None, {"ears": bundle}), "speaking": (None, {"mouth": bundle})}
    monkeypatch.setattr(bootstrap, "setup_parts", lambda _preferences: parts)
    monkeypatch.setattr(bootstrap, "prepared_runtime_python", lambda *_: tmp_path / "python")
    monkeypatch.setattr(bootstrap, "ensure_runtime", lambda *_: tmp_path / "python")

    def put(model, content=MODEL):
        path = tmp_path / "models" / model / "pinned/model.bin"
        path.parent.mkdir(parents=True)
        path.write_bytes(content)

    return put


def test_a_start_reads_no_model_when_all_of_voice_is_here(voice, tmp_path, monkeypatch):
    voice("ears")
    voice("mouth")

    def read(*_):
        raise AssertionError("a model was read")

    monkeypatch.setattr(hashlib, "file_digest", read)
    assert bootstrap.install(tmp_path, {}, lambda **_: None) == tmp_path / "python"


def test_a_start_that_has_to_download_brings_a_damaged_model_again(voice, tmp_path, monkeypatch):
    brought = []
    monkeypatch.setattr(bootstrap, "ensure_models", lambda root, progress, bundles: brought.extend(bundles))
    voice("ears", b"?" * len(MODEL))
    bootstrap.install(tmp_path, {}, lambda **_: None)
    assert sorted(brought) == ["ears", "mouth"]
