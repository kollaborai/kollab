"""Space preflight must test reuse at the model's actual destination."""

import hashlib

from kollabor_voice import bootstrap


def test_shared_cache_link_failure_at_model_destination_reserves_copy_space(monkeypatch, tmp_path):
    data = b"model-data"
    source = tmp_path / "cache" / "model.bin"
    source.parent.mkdir()
    source.write_bytes(data)
    item = {"name": "model.bin", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    bundle = {"revision": "pinned", "files": [item]}
    monkeypatch.setattr(bootstrap, "setup_parts", lambda _: {"speaking": (None, {"model": bundle})})
    monkeypatch.setattr(bootstrap, "shared_copy", lambda *_: source)

    def link_probe_succeeds_but_destination_fails(source_path, destination):
        if ".kollab-link-check-" in str(destination):
            return None
        raise OSError("the model destination rejects hard links")

    monkeypatch.setattr(bootstrap.os, "link", link_probe_succeeds_but_destination_fails)
    setup = bootstrap.Setup(tmp_path / "voice", {})

    assert setup.space == len(data)
