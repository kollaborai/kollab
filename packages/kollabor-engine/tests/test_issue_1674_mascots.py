"""Issue #1674 engine contract: safe catalog, descriptors, and revisioned state."""

import base64
import json
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine import (
    gem_appearance,  # type: ignore[import-not-found]
    mascots,  # type: ignore[import-not-found]
)
from kollabor_engine.mascots import catalog as mascot_catalog  # type: ignore[import-not-found]
from kollabor_engine.routes.agents import (  # type: ignore[import-not-found]
    MascotReferenceInvalid,
    _validate_new_mascot_references,
)
from kollabor_engine.server import create_app  # type: ignore[import-not-found]

from plugins.hub.rosters import _avatar


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as ac:
        yield ac


def _minimal_glb() -> bytes:
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"name": "Body"}, {"name": "Headwear"}],
        "buffers": [{"byteLength": 16}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 4},
            {"buffer": 0, "byteOffset": 4, "byteLength": 12},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 1, "type": "SCALAR", "min": [0], "max": [0]},
            {"bufferView": 1, "componentType": 5126, "count": 1, "type": "VEC3"},
        ],
        "animations": [
            {
                "name": "Stroll",
                "samplers": [{"input": 0, "output": 1}],
                "channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}}],
            }
        ],
    }
    chunk = json.dumps(document, separators=(",", ":")).encode()
    chunk += b" " * (-len(chunk) % 4)
    binary = struct.pack("<ffff", 0, 0, 0, 0)
    total = 12 + 8 + len(chunk) + 8 + len(binary)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(chunk), b"JSON")
        + chunk
        + struct.pack("<I4s", len(binary), b"BIN\x00")
        + binary
    )


def _skinned_glb(skin_name: str, head_y: float = 1.0) -> bytes:
    identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
    head_bind = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -head_y, 0, 1)
    binary = b"".join(
        [
            struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0),
            bytes([0, 1, 0, 0] * 3),
            struct.pack("<12f", 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0),
            bytes([0, 1, 2, 0]),
            struct.pack("<32f", *(identity + head_bind)),
        ]
    )
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "Clothing", "mesh": 0, "skin": 0},
            {"name": "Root", "children": [2]},
            {"name": "Head", "translation": [0, head_y, 0]},
        ],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2},
                        "indices": 3,
                    }
                ]
            }
        ],
        "skins": [{"name": skin_name, "joints": [1, 2], "inverseBindMatrices": 4}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 12},
            {"buffer": 0, "byteOffset": 48, "byteLength": 48},
            {"buffer": 0, "byteOffset": 96, "byteLength": 4},
            {"buffer": 0, "byteOffset": 100, "byteLength": 128},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5121, "count": 3, "type": "VEC4"},
            {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC4"},
            {"bufferView": 3, "componentType": 5121, "count": 3, "type": "SCALAR"},
            {"bufferView": 4, "componentType": 5126, "count": 2, "type": "MAT4"},
        ],
    }
    chunk = json.dumps(document, separators=(",", ":")).encode()
    chunk += b" " * (-len(chunk) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    total = 12 + 8 + len(chunk) + 8 + len(binary)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(chunk), b"JSON")
        + chunk
        + struct.pack("<I4s", len(binary), b"BIN\x00")
        + binary
    )


def _tiny_png() -> bytes:
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+cG5sAAAAASUVORK5CYII="
    )


def _hat() -> dict:
    return {
        "schemaVersion": 1,
        "kind": "part",
        "id": "local.hamburger-hat",
        "label": "Hamburger Hat",
        "slot": "headwear",
        "profile": "gem.crown.v1",
        "visual": {
            "format": "overlay2d",
            "fit": {"band": 0.2, "fit": 0.55, "rise": 0.28, "coat": "perch"},
            "poses": {
                "default": [
                    {"shape": "ellipse", "cx": 0, "cy": -0.035, "rx": 0.2, "ry": 0.035, "fill": "#D28A4B"},
                    {
                        "shape": "roundedRect",
                        "x": -0.2,
                        "y": -0.1,
                        "width": 0.4,
                        "height": 0.05,
                        "radius": 0.02,
                        "fill": "#663723",
                    },
                    {"shape": "polygon", "points": [[-0.2, -0.1], [0.2, -0.1], [0.12, -0.14]], "fill": "#F7C747"},
                ]
            },
        },
    }


def _install(root: Path, name: str, manifest: dict, assets: dict[str, bytes] | None = None) -> None:
    folder = "parts" if manifest["kind"] == "part" else "characters"
    target = root / folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest), encoding="utf-8")
    if assets:
        asset_dir = root / "assets" / manifest["id"]
        asset_dir.mkdir(parents=True, exist_ok=True)
        for asset, content in assets.items():
            (asset_dir / asset).write_bytes(content)


@pytest.fixture
def mascot_root(tmp_path, monkeypatch):
    root = tmp_path / "mascots"
    monkeypatch.setattr(mascot_catalog, "_root", lambda: root)
    key = mascot_catalog._cache_key(root)
    with mascot_catalog._CATALOG_LOCK:
        mascot_catalog._CATALOGS.pop(key, None)
    return root


@pytest.mark.asyncio
async def test_catalog_exposes_manifest_and_only_revision_bound_assets(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    poster = _tiny_png()
    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
        "slots": {"headwear": {"profile": "clay.head.v1", "format": "mesh3d", "anchor": "Headwear"}},
    }
    _install(mascot_root, "local.clay-walker.json", character, {"poster.png": poster, "body.glb": _minimal_glb()})

    catalog = mascot_catalog.get_catalog()
    assert catalog.errors == ()
    assert [item["id"] for item in catalog.items] == ["local.clay-walker", "local.hamburger-hat"]
    clay = catalog.items[0]
    assert clay["source"] == "local"
    assert clay["assets"] == {
        "model": f"/agents/mascots/local.clay-walker/{clay['revision']}/model",
        "poster": f"/agents/mascots/local.clay-walker/{clay['revision']}/poster",
    }
    assert mascot_catalog.read_asset("local.clay-walker", clay["revision"], "model")[0] == _minimal_glb()
    with pytest.raises(KeyError):
        mascot_catalog.read_asset("local.clay-walker", "0" * 64, "model")


def test_catalog_rejects_unknown_keys_duplicate_json_and_traversal(mascot_root, tmp_path):
    _install(mascot_root, "local.hamburger-hat.json", {**_hat(), "executable": "ignored"})
    _install(
        mascot_root,
        "local.bad.json",
        {
            "schemaVersion": 1,
            "kind": "character",
            "id": "local.bad",
            "label": "Bad",
            "poster": "../outside.png",
            "visual": {
                "format": "gltf",
                "model": "body.glb",
                "frame": {"center": [0, 0, 0], "size": [1, 1, 1]},
                "activities": {"idle": {"loop": True}},
            },
        },
    )
    (mascot_root / "parts" / "local.duplicate.json").write_text(
        '{"schemaVersion":1,"schemaVersion":1}', encoding="utf-8"
    )

    catalog = mascot_catalog.get_catalog()
    assert catalog.items == ()
    assert {error["code"] for error in catalog.errors} >= {"unknown_key", "invalid_asset_name", "duplicate_key"}
    assert all(not Path(error["file"]).is_absolute() for error in catalog.errors)


def test_catalog_refresh_drops_deleted_packages_and_old_asset_revisions(mascot_root):
    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
    }
    original = _minimal_glb()
    updated = original.replace(b"Body", b"Bodx")
    _install(mascot_root, "local.clay-walker.json", character, {"poster.png": _tiny_png(), "body.glb": original})
    first = mascot_catalog.refresh_catalog()
    old_item = first.items[0]
    assert mascot_catalog.read_asset(old_item["id"], old_item["revision"], "model")[0] == original

    (mascot_root / "assets/local.clay-walker/body.glb").write_bytes(updated)
    assert mascot_catalog.get_catalog() is first
    assert mascot_catalog.read_asset(old_item["id"], old_item["revision"], "model")[0] == original
    second = mascot_catalog.refresh_catalog()
    new_item = second.items[0]
    assert new_item["revision"] != old_item["revision"]
    assert mascot_catalog.read_asset(new_item["id"], new_item["revision"], "model")[0] == updated
    with pytest.raises(KeyError):
        mascot_catalog.read_asset(old_item["id"], old_item["revision"], "model")

    (mascot_root / "characters/local.clay-walker.json").unlink()
    third = mascot_catalog.refresh_catalog()
    assert third.items == ()
    with pytest.raises(KeyError):
        mascot_catalog.read_asset(new_item["id"], new_item["revision"], "model")


def test_mixed_asset_burst_uses_published_snapshot(mascot_root, monkeypatch):
    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
    }
    poster, model = _tiny_png(), _minimal_glb()
    _install(mascot_root, "local.clay-walker.json", character, {"poster.png": poster, "body.glb": model})
    item = mascot_catalog.refresh_catalog().items[0]
    monkeypatch.setattr(mascot_catalog, "build_catalog", lambda: pytest.fail("asset read rescanned disk"))
    roles = ["model", "poster"] * 48
    expected = {"model": model, "poster": poster}
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=12) as pool:
        values = list(pool.map(
            lambda role: mascot_catalog.read_asset(item["id"], item["revision"], role)[0], roles
        ))
    elapsed = time.perf_counter() - started
    assert values == [expected[role] for role in roles]
    assert elapsed < 5.0, f"96 cached mixed asset reads took {elapsed:.3f}s"


def test_bundled_catalog_uses_bundle_layout_and_keeps_local_namespace(mascot_root, tmp_path, monkeypatch):
    from kollabor_config import config_utils

    bundled = tmp_path / "bundles" / "mascots"
    monkeypatch.setattr(config_utils, "_get_bundled_dir", lambda name: bundled if name == "mascots" else None)
    _install(mascot_root, "kollab.future.json", {**_hat(), "id": "kollab.future"})
    _install(bundled, "kollab.future.json", {**_hat(), "id": "kollab.future"})
    catalog = mascot_catalog.refresh_catalog()
    assert len(catalog.items) == 1
    assert catalog.items[0]["id"] == "kollab.future"
    assert catalog.items[0]["source"] == "bundled"
    assert any(error["code"] == "invalid_id" for error in catalog.errors)


def test_asset_symlink_is_denied(mascot_root, tmp_path):
    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 0, 0], "size": [1, 1, 1]},
            "activities": {"idle": {"loop": True}},
        },
    }
    _install(mascot_root, "local.clay-walker.json", character)
    asset_dir = mascot_root / "assets" / "local.clay-walker"
    asset_dir.mkdir(parents=True)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"private")
    try:
        (asset_dir / "poster.png").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    (asset_dir / "body.glb").write_bytes(_minimal_glb())

    catalog = mascot_catalog.get_catalog()
    assert catalog.items == ()
    assert catalog.errors[0]["code"] in {"unsafe_path", "unreadable_file"}


def test_poster_dimensions_are_bounded_before_decode():
    assert mascot_catalog.validate_poster(_tiny_png(), "poster.png") == "image/png"
    huge = bytearray(_tiny_png())
    struct.pack_into(">II", huge, 16, 513, 1)
    with pytest.raises(mascot_catalog.MascotValidationError, match="poster_dimensions"):
        mascot_catalog.validate_poster(bytes(huge), "poster.png")


def test_mascot_descriptor_round_trips_through_roster_parser():
    assert _avatar({"kind": "mascot", "id": "local.clay-walker"}, "persona", {}) == {
        "kind": "mascot",
        "id": "local.clay-walker",
    }
    with pytest.raises(ValueError):
        _avatar({"kind": "mascot", "id": "../outside"}, "persona", {})


def test_skinned_part_requires_matching_joint_rest_and_bind_data():
    signature = {
        "joints": frozenset({"Root", "Head"}),
        "rest": {
            "Root": ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)),
            "Head": ((0, 1, 0), (0, 0, 0, 1), (1, 1, 1)),
        },
        "inverseBind": {"Root": (1, 0, 0), "Head": (0, 1, 0)},
    }
    part_contract = {"skins": {"ClothingRig": signature}}
    character_contract = {"skins": {"ClayRig": signature}}
    assert mascot_catalog.compatible_skin(part_contract, character_contract, "ClayRig")
    changed = {**signature, "inverseBind": {"Root": (1, 0, 0), "Head": (0, 2, 0)}}
    assert not mascot_catalog.compatible_skin(
        {"skins": {"ClothingRig": changed}}, character_contract, "ClayRig"
    )


def test_skinned_glb_fixture_matches_by_joint_name_and_bind_pose():
    character = mascot_catalog.validate_glb(_skinned_glb("ClayRig"))
    clothing = mascot_catalog.validate_glb(_skinned_glb("ClothingRig"))
    incompatible = mascot_catalog.validate_glb(_skinned_glb("OtherRig", head_y=2))
    assert mascot_catalog.compatible_skin(clothing, character, "ClayRig")
    assert not mascot_catalog.compatible_skin(incompatible, character, "ClayRig")


def test_skinned_character_slot_validates_named_skin_without_rigid_anchor(monkeypatch):
    body_glb = _skinned_glb("WalkerSkin")
    poster = _tiny_png()
    manifest = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.synthetic-walker",
        "label": "Synthetic Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 0.5, 0], "size": [1, 1, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
        "slots": {
            "clothing": {
                "profile": "walker.body.v1",
                "format": "skinnedMesh3d",
                "skin": "WalkerSkin",
            }
        },
    }
    model_info = {
        "nodes": {"Clothing", "Root", "Head"},
        "clips": {"Stroll"},
        "skins": {"WalkerSkin": {}},
        "usedSkins": {"WalkerSkin"},
    }
    monkeypatch.setattr(mascot_catalog, "validate_glb", lambda _data: model_info)

    def asset_read(_item_id, filename, _limit):
        return {"poster.png": poster, "body.glb": body_glb}[filename]

    _, assets, checked_model = mascot_catalog._validate_manifest(
        manifest, "characters/local.synthetic-walker.json", asset_read
    )

    assert set(assets) == {"poster", "model"}
    assert checked_model["usedSkins"] == {"WalkerSkin"}


def test_appearance_validation_rejects_incompatible_skinned_part():
    character_contract = mascot_catalog.validate_glb(_skinned_glb("ClayRig"))
    part_contract = mascot_catalog.validate_glb(_skinned_glb("ClothingRig", head_y=2))
    character = {
        "id": "local.clay-walker",
        "kind": "character",
        "slots": {
            "clothing": {
                "profile": "clay.body.v1",
                "format": "skinnedMesh3d",
                "skin": "ClayRig",
            }
        },
    }
    part = {
        "id": "local.clay-shirt",
        "kind": "part",
        "slot": "clothing",
        "profile": "clay.body.v1",
        "visual": {"format": "skinnedMesh3d"},
    }
    catalog = SimpleNamespace(
        items=(character, part),
        contracts={
            "local.clay-walker": character_contract,
            "local.clay-shirt": part_contract,
        },
    )
    with pytest.raises(MascotReferenceInvalid, match="partsByCharacter"):
        _validate_new_mascot_references(
            {
                "gems": {
                    "lapis": {
                        "partsByCharacter": {
                            "local.clay-walker": {"clothing": "local.clay-shirt"}
                        }
                    }
                }
            },
            {"gems": {}},
            catalog,
        )


def test_gem_eyewear_matches_profile_and_unsupported_slot_is_rejected():
    eyewear = {
        "id": "local.glasses",
        "kind": "part",
        "slot": "eyewear",
        "profile": "gem.face.v1",
        "visual": {"format": "overlay2d"},
    }
    contradictory_clothing = {
        "id": "local.clothing",
        "kind": "part",
        "slot": "clothing",
        "profile": "gem.face.v1",
        "visual": {"format": "overlay2d"},
    }
    catalog = SimpleNamespace(items=(eyewear, contradictory_clothing), contracts={})
    _validate_new_mascot_references(
        {"gems": {"lapis": {"partsByCharacter": {"kollab.gem": {"eyewear": "local.glasses"}}}}},
        {"gems": {}},
        catalog,
    )
    with pytest.raises(MascotReferenceInvalid, match="partsByCharacter"):
        _validate_new_mascot_references(
            {"gems": {"lapis": {"partsByCharacter": {"kollab.gem": {"clothing": "local.clothing"}}}}},
            {"gems": {}},
            catalog,
        )


@pytest.mark.asyncio
async def test_appearance_revision_conflict_and_missing_revision(client, mascot_root):
    first = (await client.get("/agents/appearance")).json()
    assert len(first["revision"]) == 64
    missing = await client.put("/agents/appearance", json={"gems": {}})
    assert missing.status_code == 400

    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
        "slots": {"headwear": {"profile": "clay.head.v1", "format": "mesh3d", "anchor": "Headwear"}},
    }
    _install(mascot_root, "local.clay-walker.json", character, {"poster.png": _tiny_png(), "body.glb": _minimal_glb()})
    part = {
        "schemaVersion": 1,
        "kind": "part",
        "id": "local.clay-hat",
        "label": "Clay Hat",
        "slot": "headwear",
        "profile": "clay.head.v1",
        "visual": {"format": "mesh3d", "model": "hat.glb"},
    }
    _install(mascot_root, "local.clay-hat.json", part, {"hat.glb": _minimal_glb()})
    selected = {
        "revision": first["revision"],
        "gems": {
            "lapis": {
                "avatar": {"kind": "mascot", "id": "local.clay-walker"},
                "partsByCharacter": {"local.clay-walker": {"headwear": "local.clay-hat"}},
            }
        },
    }
    saved = await client.put("/agents/appearance", json=selected)
    assert saved.status_code == 200
    assert saved.json()["revision"] != first["revision"]
    assert saved.json()["gems"]["lapis"]["avatar"] == {"kind": "mascot", "id": "local.clay-walker"}
    stale_missing = await client.put(
        "/agents/appearance",
        json={
            "revision": first["revision"],
            "gems": {"lapis": {"avatar": {"kind": "mascot", "id": "local.missing"}}},
        },
    )
    assert stale_missing.status_code == 409
    assert stale_missing.json()["detail"]["code"] == "appearance_conflict"
    stale = await client.put("/agents/appearance", json=selected)
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "appearance_conflict"
    # A retained reference remains round-trippable after its package disappears.
    (mascot_root / "characters" / "local.clay-walker.json").unlink()
    retained = await client.put(
        "/agents/appearance",
        json={**selected, "revision": saved.json()["revision"]},
    )
    assert retained.status_code == 200
    invalid = await client.put(
        "/agents/appearance",
        json={
            "revision": retained.json()["revision"],
            "gems": {"lapis": {"avatar": {"kind": "mascot", "id": "local.missing"}}},
        },
    )
    assert invalid.status_code == 422
    malformed = await client.put(
        "/agents/appearance",
        json={
            "revision": retained.json()["revision"],
            "gems": {"lapis": {"avatar": {"kind": "mascot", "id": "../../outside"}}},
        },
    )
    assert malformed.status_code == 422
    invalid_revision = await client.put(
        "/agents/appearance", json={"revision": "g" * 64, "gems": {}}
    )
    assert invalid_revision.status_code == 400


@pytest.mark.asyncio
async def test_mascot_routes_return_catalog_and_nosniff_asset(client, mascot_root):
    character = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": {"idle": {"clip": "Stroll", "loop": True}},
        },
    }
    _install(mascot_root, "local.clay-walker.json", character, {"poster.png": _tiny_png(), "body.glb": _minimal_glb()})
    listed = await client.get("/agents/mascots")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == "local.clay-walker"
    assert listed.json()["catalogRevision"]
    model_url = listed.json()["items"][0]["assets"]["model"]
    served = await client.get(model_url)
    assert served.status_code == 200
    assert served.headers["content-type"] == "model/gltf-binary"
    assert served.headers["x-content-type-options"] == "nosniff"
    missing = await client.get("/agents/mascots/local.clay-walker/" + "0" * 64 + "/model")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_catalog_scan_runs_off_the_async_event_loop(client, mascot_root, monkeypatch):
    loop_thread = threading.get_ident()
    worker_threads = []
    original = mascot_catalog.refresh_catalog

    def refresh():
        worker_threads.append(threading.get_ident())
        return original()

    monkeypatch.setattr(mascots, "refresh_catalog", refresh)
    response = await client.get("/agents/mascots")
    assert response.status_code == 200
    assert worker_threads and worker_threads[0] != loop_thread


def test_concurrent_birth_updates_do_not_overwrite_each_other(appearance_store):
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(gem_appearance.record_births, [name]) for name in ("lapis", "ruby")]
        for future in futures:
            future.result(timeout=5)
    saved = json.loads(appearance_store.read_text(encoding="utf-8"))
    assert set(saved["born"]) == {"lapis", "ruby"}


def test_concurrent_saves_share_one_revision_and_only_one_wins(appearance_store):
    gem_appearance._write(gem_appearance.normalize({"gems": {"lapis": {"hat": "beret"}}}))
    revision = gem_appearance.appearance_revision(gem_appearance.load_appearance())

    def save(face: str):
        return gem_appearance.save_appearance(
            {"revision": revision, "gems": {"lapis": {"face": face}}},
            expected_revision=revision,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(save, face) for face in ("kawaii", "disney")]
    outcomes = []
    for future in futures:
        try:
            outcomes.append(future.result(timeout=5))
        except gem_appearance.AppearanceConflict:
            outcomes.append("conflict")
    assert sum(result != "conflict" for result in outcomes) == 1
    assert len(gem_appearance.load_appearance()["gems"]["lapis"]) == 1


def test_birth_and_studio_save_share_lock_without_lost_updates(appearance_store):
    gem_appearance._write(gem_appearance.normalize({"gems": {"lapis": {"hat": "beret"}}}))
    revision = gem_appearance.appearance_revision(gem_appearance.load_appearance())

    def save_studio():
        return gem_appearance.save_appearance(
            {"gems": {"lapis": {"face": "kawaii"}}}, expected_revision=revision
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        save = pool.submit(save_studio)
        birth = pool.submit(gem_appearance.record_births, ["ruby"])
        save.result(timeout=5)
        birth.result(timeout=5)
    saved = gem_appearance.load_appearance()
    assert saved["born"].get("ruby") is not None
    assert saved["gems"]["lapis"] == {"face": "kawaii"}
    assert gem_appearance.appearance_revision(saved) == gem_appearance.appearance_revision(
        {"season": saved["season"], "gems": saved["gems"]}
    )


def test_appearance_selection_counts_reject_truncation():
    too_many = {f"local.character-{index}": {} for index in range(gem_appearance.MAX_PART_CHARACTERS + 1)}
    with pytest.raises(gem_appearance.AppearanceInvalid, match="partsByCharacter"):
        gem_appearance.validate_appearance_bounds({"gems": {"lapis": {"partsByCharacter": too_many}}})


@pytest.mark.asyncio
async def test_mascot_catalog_route_requires_engine_auth(client, monkeypatch):
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    response = await client.get("/agents/mascots")
    assert response.status_code == 401
