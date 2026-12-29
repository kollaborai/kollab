"""Issue #2630: a character slot's anchor is a non-empty node name, for rigid and flat parts alike."""

import pytest
from kollabor_engine.mascots import catalog as mascot_catalog  # type: ignore[import-not-found]


def _character(anchor: str) -> dict:
    return {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.anchor-walker",
        "label": "Anchor Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 0.5, 0], "size": [1, 1, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
        "slots": {"headwear": {"profile": "walker.head.v1", "format": "mesh3d", "anchor": anchor}},
    }


def _validate(monkeypatch, anchor: str):
    # A model with a node named "" (glTF allows any string) and one named "Head".
    model_info = {"nodes": {"", "Head"}, "clips": {"Stroll"}, "skins": {}, "usedSkins": set()}
    monkeypatch.setattr(mascot_catalog, "validate_glb", lambda _data: model_info)
    monkeypatch.setattr(mascot_catalog, "validate_poster", lambda *args, **kwargs: None, raising=False)
    files = {"poster.png": b"poster", "body.glb": b"glb"}
    return mascot_catalog._validate_manifest(
        _character(anchor), "characters/local.anchor-walker.json", lambda _id, name, _limit: files[name]
    )


def test_a_rigid_slot_anchored_on_an_empty_name_is_refused(monkeypatch):
    with pytest.raises(mascot_catalog.MascotValidationError) as refused:
        _validate(monkeypatch, "")
    assert (refused.value.code, refused.value.field) == ("invalid_anchor", "slots.headwear.anchor")


def test_a_rigid_slot_anchored_on_a_named_node_is_kept(monkeypatch):
    _, assets, _ = _validate(monkeypatch, "Head")
    assert set(assets) == {"poster", "model"}
