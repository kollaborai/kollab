"""A shared model is linked at its destination before preflight discounts its size."""

from kollabor_voice import bootstrap


def test_shared_model_linked_at_destination_needs_no_copy_space(monkeypatch, tmp_path):
    size = 1024
    source = tmp_path / "cached-model.bin"
    source.write_bytes(b"x" * size)
    item = {"name": source.name, "size": size, "sha256": "unused-by-this-accounting-test"}
    bundle = {"revision": "pinned", "files": [item]}
    monkeypatch.setattr(bootstrap, "setup_parts", lambda _: {"speaking": (None, {"model": bundle})})
    monkeypatch.setattr(bootstrap, "shared_copy", lambda *_: source)

    setup = bootstrap.Setup(tmp_path / "models", {})

    assert setup.space == 0
    assert (tmp_path / "models/models/model/pinned/cached-model.bin").samefile(source)


def test_shared_model_reserves_space_when_hardlinks_are_unavailable(monkeypatch, tmp_path):
    size = 1024
    source = tmp_path / "cached-model.bin"
    source.write_bytes(b"x" * size)
    item = {"name": source.name, "size": size, "sha256": "unused-by-this-accounting-test"}
    bundle = {"revision": "pinned", "files": [item]}
    monkeypatch.setattr(bootstrap, "setup_parts", lambda _: {"speaking": (None, {"model": bundle})})
    monkeypatch.setattr(bootstrap, "shared_copy", lambda *_: source)

    def no_hardlinks(*_):
        raise OSError("hard links are unavailable")

    monkeypatch.setattr(bootstrap.os, "link", no_hardlinks)
    setup = bootstrap.Setup(tmp_path / "models", {})

    assert setup.space == size
