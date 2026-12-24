"""Issue #2629: revisioned appearance saves, mascot avatars and per-character part picks."""

import base64
import json
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine import (
    gem_appearance,  # type: ignore[import-not-found]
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
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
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


def test_mascot_descriptor_round_trips_through_roster_parser():
    assert _avatar({"kind": "mascot", "id": "local.clay-walker"}, "persona", {}) == {
        "kind": "mascot",
        "id": "local.clay-walker",
    }
    with pytest.raises(ValueError):
        _avatar({"kind": "mascot", "id": "../outside"}, "persona", {})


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
    catalog = (await client.get("/agents/mascots")).json()
    assert {item["id"] for item in catalog["items"]} >= {"local.clay-walker", "local.clay-hat"}, catalog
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
    assert saved.status_code == 200, saved.json()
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
    # Clean-room review round 4, on e313da9a8: shape is checked before the revision, so a malformed body that is
    # also stale returns 422; a rebase could not repair it.
    stale_malformed = await client.put(
        "/agents/appearance",
        json={
            "revision": first["revision"],
            "gems": {"lapis": {"avatar": {"kind": "mascot", "id": "../../outside"}}},
        },
    )
    assert stale_malformed.status_code == 422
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
async def test_new_part_removed_after_catalog_read_is_rejected(client, mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    await client.get("/agents/mascots")
    (mascot_root / "parts" / "local.hamburger-hat.json").unlink()
    revision = (await client.get("/agents/appearance")).json()["revision"]
    response = await client.put("/agents/appearance", json={
        "revision": revision,
        "gems": {"lapis": {"partsByCharacter": {"kollab.gem": {"headwear": "local.hamburger-hat"}}}},
    })
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "partsByCharacter.kollab.gem.headwear"


@pytest.mark.asyncio
async def test_new_part_installed_after_catalog_read_is_accepted(client, mascot_root):
    await client.get("/agents/mascots")
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    revision = (await client.get("/agents/appearance")).json()["revision"]
    response = await client.put("/agents/appearance", json={
        "revision": revision,
        "gems": {"lapis": {"partsByCharacter": {"kollab.gem": {"headwear": "local.hamburger-hat"}}}},
    })
    assert response.status_code == 200
    assert response.json()["gems"]["lapis"]["partsByCharacter"]["kollab.gem"]["headwear"] == "local.hamburger-hat"


# Clean-room review round 3, on 1cc114fd9: a new character key whose only slot is null skipped the
# catalog check, so an unknown character ID was saved.
def test_new_character_with_only_empty_slots_is_rejected():
    catalog = SimpleNamespace(items=(), contracts={})
    missing = {"gems": {"lapis": {"partsByCharacter": {"local.missing": {"headwear": None}}}}}
    with pytest.raises(MascotReferenceInvalid, match=r"partsByCharacter\.local\.missing"):
        _validate_new_mascot_references(missing, {"gems": {}}, catalog)
    # A missing character the look already had stays, and the gem needs no catalog entry.
    _validate_new_mascot_references(missing, missing, catalog)
    gem = {"gems": {"lapis": {"partsByCharacter": {"kollab.gem": {"headwear": None}}}}}
    _validate_new_mascot_references(gem, {"gems": {}}, catalog)


# Clean-room review round 5, on d0954b7d2: malformed mascot picks were dropped by normalization and saved as 200.
@pytest.mark.asyncio
async def test_malformed_mascot_picks_are_refused_not_dropped(client, mascot_root):
    current = (await client.get("/agents/appearance")).json()["revision"]
    stale = "0" * 64
    for revision in (current, stale):
        not_an_object = await client.put(
            "/agents/appearance",
            json={"revision": revision, "gems": {"lapis": {"partsByCharacter": "invalid"}}},
        )
        assert not_an_object.status_code == 422
        assert not_an_object.json()["detail"]["field"] == "gems.lapis.partsByCharacter"
    bad_key = await client.put(
        "/agents/appearance",
        json={
            "revision": current,
            "gems": {"bad key": {"partsByCharacter": {"local.missing": {"headwear": "local.missing"}}}},
        },
    )
    assert bad_key.status_code == 422
    assert bad_key.json()["detail"]["field"] == "gems.bad key"


@pytest.mark.asyncio
async def test_clearing_every_pick_of_a_look_is_not_malformed(client, mascot_root):
    current = (await client.get("/agents/appearance")).json()["revision"]
    cleared = await client.put(
        "/agents/appearance",
        json={"revision": current, "gems": {"lapis": {"partsByCharacter": {}}}},
    )
    assert cleared.status_code == 200


# Clean-room review round 6, on 2b9d17f87: a gems value or a look that is not an object normalized to nothing,
# so a save erased the saved picks.
@pytest.mark.asyncio
async def test_gems_and_looks_that_are_not_objects_are_refused(client, mascot_root):
    current = (await client.get("/agents/appearance")).json()["revision"]
    for revision in (current, "0" * 64):
        not_a_map = await client.put("/agents/appearance", json={"revision": revision, "gems": []})
        assert not_a_map.status_code == 422
        assert not_a_map.json()["detail"] == {"code": "invalid_appearance", "field": "gems"}
    not_a_look = await client.put("/agents/appearance", json={"revision": current, "gems": {"lapis": "x"}})
    assert not_a_look.status_code == 422
    assert not_a_look.json()["detail"] == {"code": "invalid_appearance", "field": "gems.lapis"}


@pytest.mark.asyncio
async def test_a_season_that_is_not_a_slug_is_refused(client, mascot_root):
    current = (await client.get("/agents/appearance")).json()["revision"]
    bad = await client.put("/agents/appearance", json={"revision": current, "season": 5, "gems": {}})
    assert bad.status_code == 422
    assert bad.json()["detail"] == {"code": "invalid_appearance", "field": "season"}


@pytest.mark.asyncio
async def test_oversized_document_returns_too_large(client):
    revision = (await client.get("/agents/appearance")).json()["revision"]
    response = await client.put(
        "/agents/appearance",
        json={
            "revision": revision,
            "gems": {},
            "padding": "x" * (gem_appearance.MAX_APPEARANCE_BYTES + 1),
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "appearance_too_large"


# Clean-room review round 7, on 80020af5e: an empty slot map under a new character was normalized away, so the
# reference check (round 3) never saw it.
@pytest.mark.asyncio
async def test_a_new_unknown_character_with_an_empty_slot_map_is_refused(client, mascot_root):
    current = (await client.get("/agents/appearance")).json()["revision"]
    missing = {"revision": current, "gems": {"lapis": {"partsByCharacter": {"local.missing": {}}}}}
    refused = await client.put("/agents/appearance", json=missing)
    assert refused.status_code == 422
    assert refused.json()["detail"] == {"code": "invalid_mascot_reference", "field": "partsByCharacter.local.missing"}
    gem = {"revision": current, "gems": {"lapis": {"partsByCharacter": {"kollab.gem": {}}}}}
    assert (await client.put("/agents/appearance", json=gem)).status_code == 200


# Clean-room review round 12, on 8c750deed: a damaged appearance file refuses every save, and reopening the editor
# cannot repair it, so the refusal has its own code and names the file to fix or move.
@pytest.mark.asyncio
async def test_a_damaged_appearance_file_is_named_in_the_refusal(client, appearance_store):
    revision = (await client.get("/agents/appearance")).json()["revision"]
    appearance_store.parent.mkdir(parents=True, exist_ok=True)
    appearance_store.write_text("{broken", encoding="utf-8")

    response = await client.put("/agents/appearance", json={"revision": revision, "gems": {}})

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "appearance_unreadable", "field": "~/hub/appearance.json"}
    assert appearance_store.read_text(encoding="utf-8") == "{broken"
