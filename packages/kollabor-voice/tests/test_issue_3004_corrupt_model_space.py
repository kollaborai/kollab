from kollabor_voice.bootstrap import Setup


def test_setup_reserves_space_for_same_size_corrupt_model(tmp_path):
    bundle = {
        "revision": "rev",
        "base_url": "https://example.invalid/",
        "files": [{"name": "model.bin", "size": 4, "sha256": "0" * 64}],
    }
    target = tmp_path / "models" / "picked" / "rev" / "model.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"nope")

    setup = Setup(tmp_path, {"hearing": (None, {"picked": bundle})})

    assert setup.space == 4
    assert setup.missing
