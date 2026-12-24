"""Issue #2628: the engine's installed mascot library catalog and asset routes."""

import base64
import json
import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine import (
    mascots,  # type: ignore[import-not-found]
    server,  # type: ignore[import-not-found]
)
from kollabor_engine.mascots import catalog as mascot_catalog  # type: ignore[import-not-found]
from kollabor_engine.server import create_app  # type: ignore[import-not-found]


@pytest_asyncio.fixture
async def client(monkeypatch):
    # No voice: each app's voice control adds a process-wide revoke listener that only its shutdown removes,
    # and the leftovers slow the voice tests that run later in the same process.
    monkeypatch.setattr(server, "_wire_voice", lambda _app, _port: None)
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
    yield root
    with mascot_catalog._CATALOG_LOCK:
        mascot_catalog._CATALOGS.pop(key, None)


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


@pytest.mark.asyncio
async def test_mascot_catalog_route_requires_engine_auth(client, monkeypatch):
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    response = await client.get("/agents/mascots")
    assert response.status_code == 401


EXAMPLES = Path(__file__).resolve().parents[3] / "bundles" / "mascots" / "examples"


def test_reference_examples_load_without_diagnostics(mascot_root):
    """Every shipped example installs with the documented layout and validates cleanly."""
    for manifest_path in sorted(EXAMPLES.glob("*/local.*.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        visual = manifest["visual"]
        names = [manifest.get("poster"), visual.get("model")]
        assets = {name: (manifest_path.parent / name).read_bytes() for name in names if name}
        _install(mascot_root, manifest_path.name, manifest, assets)

    snapshot = mascot_catalog.build_catalog(mascot_root)

    assert snapshot.errors == ()
    assert [item["id"] for item in snapshot.items] == [
        "local.clay-walker",
        "local.clay-walker-headwear",
        "local.hamburger-hat",
        "local.puddle",
    ]
    clay = next(item for item in snapshot.items if item["id"] == "local.clay-walker")
    assert set(clay["assets"]) == {"model", "poster"}


def test_missing_asset_is_reported_as_missing_not_unsafe(mascot_root):
    """A manifest whose poster file is absent names the real problem for the person fixing it."""
    character = json.loads((EXAMPLES / "puddle" / "local.puddle.json").read_text(encoding="utf-8"))
    _install(mascot_root, "local.puddle.json", character)

    snapshot = mascot_catalog.build_catalog(mascot_root)

    assert snapshot.items == ()
    assert [(error["file"], error["code"]) for error in snapshot.errors] == [("local.puddle.json", "missing_asset")]


# Clean-room review of d2a30f3b4: each test below failed before its fix.


def _walker(activities: dict) -> dict:
    return {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.clay-walker",
        "label": "Clay Walker",
        "poster": "poster.png",
        "visual": {
            "format": "gltf",
            "model": "body.glb",
            "frame": {"center": [0, 1, 0], "size": [2, 2, 1]},
            "activities": activities,
        },
    }


@pytest.mark.skipif(not hasattr(__import__("os"), "mkfifo"), reason="needs named pipes")
def test_fifo_manifest_is_refused_without_blocking_the_scan(mascot_root):
    import os

    _install(mascot_root, "local.hamburger-hat.json", _hat())
    fifo = mascot_root / "parts" / "local.pipe.json"
    os.mkfifo(fifo)
    pool = ThreadPoolExecutor(1)
    future = pool.submit(mascot_catalog.build_catalog, mascot_root)
    try:
        snapshot = future.result(timeout=10)
    finally:
        if not future.done():
            # Let a scan stuck in open() go, so a failing run ends instead of hanging the suite.
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        pool.shutdown(wait=True)
    assert [item["id"] for item in snapshot.items] == ["local.hamburger-hat"]
    assert {"file": "local.pipe.json", "code": "unsafe_file", "field": "asset"} in snapshot.errors


def test_oversized_json_integer_is_a_diagnostic_not_a_crash(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    (mascot_root / "parts" / "local.big.json").write_text('{"n": ' + "9" * 5000 + "}", encoding="utf-8")
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert [item["id"] for item in snapshot.items] == ["local.hamburger-hat"]
    assert {"file": "local.big.json", "code": "invalid_json", "field": "manifest"} in snapshot.errors


def test_symlinked_root_is_refused_without_listing_its_target(tmp_path):
    outside = tmp_path / "outside"
    (outside / "parts").mkdir(parents=True)
    (outside / "parts" / "secret-name.json").write_text("{}", encoding="utf-8")
    root = tmp_path / "mascots"
    root.symlink_to(outside, target_is_directory=True)
    snapshot = mascot_catalog.build_catalog(root)
    assert snapshot.items == ()
    assert snapshot.errors == ({"file": "mascots", "code": "unsafe_path", "field": "root"},)


def test_truncated_png_poster_is_refused():
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(_tiny_png()[:24], "poster.png")
    broken_crc = bytearray(_tiny_png())
    broken_crc[-5] ^= 0xFF
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(bytes(broken_crc), "poster.png")


def test_gltf_activity_without_a_clip_is_refused(mascot_root):
    activities = {"idle": {"clip": "Stroll", "loop": True}, "working": {"loop": True}}
    assets = {"poster.png": _tiny_png(), "body.glb": _minimal_glb()}
    _install(mascot_root, "local.clay-walker.json", _walker(activities), assets)
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert snapshot.items == ()
    missing = {"file": "local.clay-walker.json", "code": "missing_clip", "field": "visual.activities.working.clip"}
    assert missing in snapshot.errors


def test_catalog_revision_changes_when_only_diagnostics_change(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    before = mascot_catalog.build_catalog(mascot_root).revision
    (mascot_root / "parts" / "local.broken.json").write_text("{", encoding="utf-8")
    assert mascot_catalog.build_catalog(mascot_root).revision != before


# Second clean-room round, on 3e1b9a03c: each test below failed before its fix.


def _glb(document: dict, binary: bytes) -> bytes:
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


def test_lone_surrogate_in_a_manifest_is_a_diagnostic(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    text = json.dumps({**_hat(), "id": "local.surrogate"}).replace('"Hamburger Hat"', '"\\ud800"')
    (mascot_root / "parts" / "local.surrogate.json").write_text(text, encoding="utf-8")
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert [item["id"] for item in snapshot.items] == ["local.hamburger-hat"]
    assert {"file": "local.surrogate.json", "code": "invalid_json", "field": "manifest"} in snapshot.errors
    json.dumps(snapshot.items, ensure_ascii=False).encode("utf-8")


def test_folder_swapped_for_a_link_after_its_check_is_not_listed(mascot_root, tmp_path, monkeypatch):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private-name.json").write_text("{}", encoding="utf-8")
    checked = mascot_catalog._safe_read_marker_dir

    def check_then_swap(directory, root):
        checked(directory, root)
        if directory == mascot_root / "parts":
            directory.rename(mascot_root / "parts-saved")
            directory.symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(mascot_catalog, "_safe_read_marker_dir", check_then_swap)
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert all(error["file"] != "private-name.json" for error in snapshot.errors)
    assert snapshot.items == ()


def test_keyframe_times_are_read_from_the_data_not_the_declared_max():
    lying = bytearray(_minimal_glb())
    struct.pack_into("<f", lying, len(lying) - 16, 100.0)  # the one keyframe time; the accessor still says max 0
    with pytest.raises(mascot_catalog.MascotValidationError, match="animation_too_long"):
        mascot_catalog.validate_glb(bytes(lying))


def test_triangle_budget_counts_every_node_that_draws_a_mesh():
    vertices = 30_000  # 10,000 triangles, drawn by six nodes
    binary = bytes(vertices * 12)
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": list(range(6))}],
        "nodes": [{"name": f"copy{n}", "mesh": 0} for n in range(6)],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": vertices, "type": "VEC3"}],
    }
    with pytest.raises(mascot_catalog.MascotValidationError, match="too_many_triangles"):
        mascot_catalog.validate_glb(_glb(document, binary))
    document["nodes"] = document["nodes"][:5]
    document["scenes"][0]["nodes"] = list(range(5))
    mascot_catalog.validate_glb(_glb(document, binary))


# Fourth clean-room round, on 3ff944907: each test below failed before its fix.

TINY_JPEG = base64.b64decode(
    "/9j/wAALCAABAAEBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEG"
    "E1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG"
    "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9sAQwAWFhYWFhYm"
    "FhYmNiYmJjZJNjY2NklcSUlJSUlcb1xcXFxcXG9vb29vb29vhoaGhoaGnJycnJyvr6+vr6+vr6+v/9oACAEBAAA/AOur/9k="
)


def test_a_surrogate_in_a_diagnostic_still_encodes(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    (mascot_root / "parts" / "local.dup.json").write_text('{"\\ud800": 1, "\\ud800": 2}', encoding="utf-8")
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert [item["id"] for item in snapshot.items] == ["local.hamburger-hat"]
    assert [error["file"] for error in snapshot.errors] == ["local.dup.json"]
    json.dumps(snapshot.errors, ensure_ascii=False).encode("utf-8")


def test_an_unusable_root_has_its_own_revision(tmp_path):
    empty = mascot_catalog.build_catalog(tmp_path / "missing").revision
    outside = tmp_path / "outside"
    outside.mkdir()
    linked = tmp_path / "mascots"
    linked.symlink_to(outside, target_is_directory=True)
    assert mascot_catalog.build_catalog(linked).revision != empty


@pytest.mark.skipif(
    not hasattr(__import__("os"), "geteuid") or __import__("os").geteuid() == 0,
    reason="needs POSIX permissions that apply to this user",
)
def test_an_unreadable_library_folder_is_a_diagnostic(mascot_root):
    _install(mascot_root, "local.hamburger-hat.json", _hat())
    mascot_root.chmod(0o600)  # the folder lists, but nothing inside can be looked up
    try:
        snapshot = mascot_catalog.build_catalog(mascot_root)
    finally:
        mascot_root.chmod(0o755)
    assert snapshot.items == ()
    assert {"file": "parts", "code": "unreadable_directory", "field": "directory"} in snapshot.errors


def test_keyframe_budget_counts_the_times_too():
    times = 20_001
    binary = bytes(times * 4) + struct.pack("<fff", 0, 0, 0)
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Body"}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": times * 4},
            {"buffer": 0, "byteOffset": times * 4, "byteLength": 12},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": times, "type": "SCALAR", "min": [0], "max": [0]},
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
    with pytest.raises(mascot_catalog.MascotValidationError, match="too_many_animation_samples"):
        mascot_catalog.validate_glb(_glb(document, binary))


def test_truncated_jpeg_poster_is_refused():
    assert mascot_catalog.validate_poster(TINY_JPEG, "poster.jpg") == "image/jpeg"
    start_of_scan = TINY_JPEG.index(b"\xff\xda")
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(TINY_JPEG[:start_of_scan], "poster.jpg")


# Fifth clean-room round, on 3fcb88198: each test below failed before its fix.


def test_no_scanned_manifest_loses_its_diagnostic(mascot_root):
    (mascot_root / "parts").mkdir(parents=True, exist_ok=True)
    for n in range(mascot_catalog.MAX_ENTRIES + 1):
        (mascot_root / "parts" / f"local.bad{n:03}.json").write_text("{", encoding="utf-8")
    errors = mascot_catalog.build_catalog(mascot_root).errors
    assert {"file": "mascots", "code": "too_many_entries", "field": "catalog"} in errors
    assert sum(error["code"] == "invalid_json" for error in errors) == mascot_catalog.MAX_ENTRIES


def test_png_with_undecodable_image_data_is_refused():
    png = _tiny_png()
    start = png.index(b"IDAT") - 4
    length = struct.unpack_from(">I", png, start)[0]
    garbage = b"x" * length
    chunk = struct.pack(">I", length) + b"IDAT" + garbage + struct.pack(">I", zlib.crc32(b"IDAT" + garbage))
    broken = png[:start] + chunk + png[start + 12 + length :]
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(broken, "poster.png")


def test_every_primitive_attribute_must_name_an_accessor():
    binary = bytes(36)
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Body", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 999}}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
    }
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_mesh"):
        mascot_catalog.validate_glb(_glb(document, binary))
    document["meshes"][0]["primitives"][0]["attributes"]["NORMAL"] = 0
    mascot_catalog.validate_glb(_glb(document, binary))


# Sixth clean-room round, on 28f939bdb: each test below failed before its fix.


def _png_with_data(png: bytes, image_data: bytes) -> bytes:
    start = png.index(b"IDAT") - 4
    length = struct.unpack_from(">I", png, start)[0]
    chunk = struct.pack(">I", len(image_data)) + b"IDAT" + image_data
    chunk += struct.pack(">I", zlib.crc32(b"IDAT" + image_data))
    return png[:start] + chunk + png[start + 12 + length :]


def test_jpeg_with_a_bare_scan_marker_is_refused():
    start_of_scan = TINY_JPEG.index(b"\xff\xda")
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(TINY_JPEG[:start_of_scan] + b"\xff\xda\xff\xd9", "poster.jpg")


def test_png_whose_data_is_short_of_its_rows_is_refused():
    png = _tiny_png()
    assert mascot_catalog.validate_poster(_png_with_data(png, zlib.compress(b"\x00\x00\x00")), "p.png") == "image/png"
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(_png_with_data(png, zlib.compress(b"\x00")), "poster.png")


def test_sparse_views_must_hold_what_they_promise():
    binary = bytes(36) + bytes(4) + bytes(4)
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Body", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 4},
            {"buffer": 0, "byteOffset": 40, "byteLength": 4},
        ],
        "accessors": [
            {
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "sparse": {
                    "count": 3,
                    "indices": {"bufferView": 1, "componentType": 5121},
                    "values": {"bufferView": 2},
                },
            }
        ],
    }
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_accessor"):
        mascot_catalog.validate_glb(_glb(document, binary))


# Seventh clean-room round, on 921276a97: each test below failed before its fix.


def _triangle_document() -> tuple[dict, bytes]:
    binary = bytes(36)
    return {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Body", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
    }, binary


def test_a_primitive_material_must_exist():
    document, binary = _triangle_document()
    document["meshes"][0]["primitives"][0]["material"] = 999
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_mesh"):
        mascot_catalog.validate_glb(_glb(document, binary))
    document["materials"] = [{"name": "Clay"}]
    document["meshes"][0]["primitives"][0]["material"] = 0
    mascot_catalog.validate_glb(_glb(document, binary))


def test_a_material_texture_must_exist():
    document, binary = _triangle_document()
    document["materials"] = [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 999}}}]
    document["meshes"][0]["primitives"][0]["material"] = 0
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_material"):
        mascot_catalog.validate_glb(_glb(document, binary))


def test_a_skin_skeleton_must_be_a_node():
    data = _skinned_glb("clay-walker.body")
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + length])
    binary = data[20 + length + 8 :]
    document["skins"][0]["skeleton"] = 999
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_skin"):
        mascot_catalog.validate_glb(_glb(document, binary))
    document["skins"][0]["skeleton"] = 1
    mascot_catalog.validate_glb(_glb(document, binary))


# Eighth clean-room round, on 5b63e8b7d: this test failed before its fix.


def test_a_scan_marker_inside_metadata_is_not_a_scan():
    start_of_scan = TINY_JPEG.index(b"\xff\xda")
    fake_scan = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + b"\x12\x34"
    metadata = b"\xff\xe1" + (len(fake_scan) + 2).to_bytes(2, "big") + fake_scan
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(TINY_JPEG[:start_of_scan] + metadata + b"\xff\xd9", "poster.jpg")


# Ninth clean-room round, on 9bd984f13: this test failed before its fix.


def test_an_empty_scan_closed_early_is_refused():
    start_of_scan = TINY_JPEG.index(b"\xff\xda")
    header_end = start_of_scan + 2 + int.from_bytes(TINY_JPEG[start_of_scan + 2 : start_of_scan + 4], "big")
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(TINY_JPEG[:header_end] + b"\xff\xd9\x12\xff\xd9", "poster.jpg")


# Tenth clean-room round, on b6c68aba3: this test failed before its fix.


@pytest.mark.parametrize(
    "children",
    [
        [{"name": "Body", "mesh": 0, "children": ""}],
        [{"name": "Body", "mesh": 0, "children": [1, 1]}, {"name": "Hand"}],
        [{"name": "Body", "mesh": 0, "children": [2]}, {"name": "Arm", "children": [2]}, {"name": "Hand"}],
    ],
    ids=["not-a-list", "listed-twice", "two-parents"],
)
def test_nodes_form_a_tree(children):
    document, binary = _triangle_document()
    document["nodes"] = children
    listed = {child for node in children if isinstance(node.get("children"), list) for child in node["children"]}
    document["scenes"][0]["nodes"] = [index for index in range(len(children)) if index not in listed]
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_node"):
        mascot_catalog.validate_glb(_glb(document, binary))


# Eleventh clean-room round, on f2e21b3b3: each test below failed before its fix.


def test_a_gltf_activity_takes_only_a_clip_and_loop(mascot_root):
    activities = {"idle": {"clip": "Stroll", "loop": True, "frames": 1}}
    assets = {"poster.png": _tiny_png(), "body.glb": _minimal_glb()}
    _install(mascot_root, "local.clay-walker.json", _walker(activities), assets)
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert snapshot.items == ()
    assert [error["file"] for error in snapshot.errors] == ["local.clay-walker.json"]


def test_moving_an_item_between_libraries_changes_the_catalog_revision(tmp_path, monkeypatch):
    from kollabor_config import config_utils

    root = tmp_path / "mascots"
    bundled = tmp_path / "bundles" / "mascots"
    monkeypatch.setattr(config_utils, "_get_bundled_dir", lambda name: bundled if name == "mascots" else None)
    _install(root, "local.hamburger-hat.json", _hat())
    as_local = mascot_catalog.build_catalog(root)
    (root / "parts" / "local.hamburger-hat.json").unlink()
    _install(bundled, "local.hamburger-hat.json", _hat())
    as_bundled = mascot_catalog.build_catalog(root)
    assert [item["source"] for item in as_local.items] == ["local"]
    assert [item["source"] for item in as_bundled.items] == ["bundled"]
    assert as_local.revision != as_bundled.revision


# Twelfth clean-room round, on d5dc9b6e9: each test below failed before its fix.


def _gray_png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    rows = zlib.compress((b"\x00" + bytes(width)) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


def _textured_glb(texture: bytes) -> bytes:
    document, binary = _triangle_document()
    padded = texture + bytes(-len(texture) % 4)
    document["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(texture)})
    document["buffers"][0]["byteLength"] = len(binary) + len(padded)
    document["images"] = [{"bufferView": 1, "mimeType": "image/png"}]
    document["textures"] = [{"source": 0}]
    return _glb(document, binary + padded)


def test_a_texture_may_be_larger_than_a_poster():
    mascot_catalog.validate_glb(_textured_glb(_gray_png(1024, 2)))


def test_an_oversized_texture_is_named_as_a_texture():
    with pytest.raises(mascot_catalog.MascotValidationError, match="^texture_dimensions:visual.model$"):
        mascot_catalog.validate_glb(_textured_glb(_gray_png(1025, 1)))


def test_a_broken_texture_is_named_as_a_texture():
    broken = _gray_png(2, 2)[:-12]
    with pytest.raises(mascot_catalog.MascotValidationError, match="^invalid_texture:visual.model$"):
        mascot_catalog.validate_glb(_textured_glb(broken))


# Thirteenth clean-room round, on 99f99a6d4: this test failed before its fix.


def test_sparse_bind_matrices_are_refused():
    data = _skinned_glb("ClayRig")
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + length])
    binary = data[20 + length + 8 :]
    offset = len(binary)  # one sparse override: Root's bind matrix becomes sixteen 2.0 values
    binary += bytes(4) + struct.pack("<16f", *[2.0] * 16)
    document["buffers"][0]["byteLength"] = len(binary)
    document["bufferViews"] += [
        {"buffer": 0, "byteOffset": offset, "byteLength": 1},
        {"buffer": 0, "byteOffset": offset + 4, "byteLength": 64},
    ]
    document["accessors"][4]["sparse"] = {
        "count": 1,
        "indices": {"bufferView": 5, "componentType": 5121},
        "values": {"bufferView": 6},
    }
    with pytest.raises(mascot_catalog.MascotValidationError, match="^invalid_skin:visual.model$"):
        mascot_catalog.validate_glb(_glb(document, binary))


# Clean-room review round 15, on f2518c5d5: links above the library folder (a moved ~/.kollab, macOS's /var) are
# the user's own layout; the no-link rule covers the library folder and everything under it.
def test_library_under_a_linked_parent_folder_loads(tmp_path):
    real = tmp_path / "real-home"
    _install(real / "mascots", "local.hamburger-hat.json", _hat())
    linked = tmp_path / "home"
    try:
        linked.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    snapshot = mascot_catalog.build_catalog(linked / "mascots")
    assert snapshot.errors == ()
    assert [item["id"] for item in snapshot.items if item.get("source") == "local"] == [_hat()["id"]]


# Clean-room review round 16, on f18d820ad: the cache keyed roots by their resolved path and kept two of them.
def _local_ids(snapshot) -> list[str]:
    return [item["id"] for item in snapshot.items if item.get("source") == "local"]


def test_a_linked_root_never_shares_the_snapshot_of_its_target(tmp_path, monkeypatch):
    real = tmp_path / "dev" / "mascots"
    _install(real, "local.hamburger-hat.json", _hat())
    linked = tmp_path / "mascots"
    try:
        linked.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    monkeypatch.setattr(mascot_catalog, "_CATALOGS", type(mascot_catalog._CATALOGS)())
    monkeypatch.setattr(mascot_catalog, "_root", lambda: real)
    assert _local_ids(mascot_catalog.get_catalog()) == ["local.hamburger-hat"]
    monkeypatch.setattr(mascot_catalog, "_root", lambda: linked)
    snapshot = mascot_catalog.get_catalog()
    assert _local_ids(snapshot) == []
    assert {"file": "mascots", "code": "unsafe_path", "field": "root"} in snapshot.errors


def test_returning_to_a_root_rebuilds_its_snapshot(tmp_path, monkeypatch):
    first = tmp_path / "first" / "mascots"
    second = tmp_path / "second" / "mascots"
    _install(first, "local.hamburger-hat.json", _hat())
    second.mkdir(parents=True)
    monkeypatch.setattr(mascot_catalog, "_CATALOGS", type(mascot_catalog._CATALOGS)())
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    assert _local_ids(mascot_catalog.get_catalog()) == ["local.hamburger-hat"]
    monkeypatch.setattr(mascot_catalog, "_root", lambda: second)
    mascot_catalog.get_catalog()
    (first / "parts" / "local.hamburger-hat.json").unlink()
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    assert _local_ids(mascot_catalog.get_catalog()) == []


def test_a_linked_bundled_library_is_not_read(tmp_path, monkeypatch, mascot_root):
    from kollabor_config import config_utils

    real = tmp_path / "elsewhere"
    _install(real, "local.hamburger-hat.json", _hat())
    linked = tmp_path / "bundled-link"
    try:
        linked.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")
    monkeypatch.setattr(config_utils, "_get_bundled_dir", lambda name: linked)
    snapshot = mascot_catalog.build_catalog(mascot_root)
    assert "local.hamburger-hat" not in [item["id"] for item in snapshot.items]


# Clean-room review round 17, on a3e24daf1: marker segment bytes after a scan header were taken for coded data.
def test_jpeg_scan_without_coded_data_is_refused():
    start_of_scan = TINY_JPEG.index(b"\xff\xda")
    scan_header = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    app1 = b"\xff\xe1\x00\x04\x12\x34"
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(TINY_JPEG[:start_of_scan] + scan_header + app1 + b"\xff\xd9", "poster.jpg")


# Clean-room review round 18, on b580187e1: the end marker was found by byte search after the scan, so its bytes
# inside a later segment were taken for the end; and an asset request under a new root kept the old snapshot.
def test_jpeg_end_marker_inside_a_segment_after_the_scan_is_not_the_end():
    assert TINY_JPEG.endswith(b"\xff\xd9")
    body = TINY_JPEG[:-2] + b"\xff\xe1\x00\x06\x12\x34\xff\xd9"
    with pytest.raises(mascot_catalog.MascotValidationError, match="invalid_poster"):
        mascot_catalog.validate_poster(body, "poster.jpg")
    assert mascot_catalog.validate_poster(body + b"\xff\xd9", "poster.jpg") == "image/jpeg"


def test_an_asset_request_under_a_new_root_drops_the_old_snapshot(tmp_path, monkeypatch):
    first = tmp_path / "first" / "mascots"
    second = tmp_path / "second" / "mascots"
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
    _install(first, "local.clay-walker.json", character, {"poster.png": _tiny_png(), "body.glb": _minimal_glb()})
    second.mkdir(parents=True)
    monkeypatch.setattr(mascot_catalog, "_CATALOGS", type(mascot_catalog._CATALOGS)())
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    snapshot = mascot_catalog.get_catalog()
    assert snapshot.errors == ()
    revision = snapshot.items[0]["revision"]
    assert mascot_catalog.read_asset("local.clay-walker", revision, "poster")[0] == _tiny_png()
    monkeypatch.setattr(mascot_catalog, "_root", lambda: second)
    with pytest.raises(KeyError):
        mascot_catalog.read_asset("local.clay-walker", revision, "poster")
    (first / "characters" / "local.clay-walker.json").unlink()
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    with pytest.raises(KeyError):
        mascot_catalog.read_asset("local.clay-walker", revision, "poster")


# Clean-room review round 19, on 8d9555c07: a malformed request returned before the old snapshot was dropped.
def test_a_malformed_asset_request_under_a_new_root_drops_the_old_snapshot(tmp_path, monkeypatch):
    first = tmp_path / "first" / "mascots"
    second = tmp_path / "second" / "mascots"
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
    _install(first, "local.clay-walker.json", character, {"poster.png": _tiny_png(), "body.glb": _minimal_glb()})
    second.mkdir(parents=True)
    monkeypatch.setattr(mascot_catalog, "_CATALOGS", type(mascot_catalog._CATALOGS)())
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    snapshot = mascot_catalog.get_catalog()
    assert snapshot.errors == ()
    revision = snapshot.items[0]["revision"]
    assert mascot_catalog.read_asset("local.clay-walker", revision, "poster")[0] == _tiny_png()
    monkeypatch.setattr(mascot_catalog, "_root", lambda: second)
    with pytest.raises(KeyError):
        mascot_catalog.read_asset("local.clay-walker", revision, "invalid")
    (first / "characters" / "local.clay-walker.json").unlink()
    monkeypatch.setattr(mascot_catalog, "_root", lambda: first)
    with pytest.raises(KeyError):
        mascot_catalog.read_asset("local.clay-walker", revision, "poster")


def test_slot_formats_match_the_character_format(mascot_root):
    # A glTF character draws only 3D parts and a frames2d character only flat ones, so a slot of the other kind
    # would offer a part that never appears.
    walker = _walker({"idle": {"clip": "Stroll", "loop": True}})
    walker["slots"] = {
        "headwear": {"profile": "clay.head.v1", "format": "overlay2d", "anchor": "Headwear", "layer": "front"}
    }
    _install(mascot_root, "local.clay-walker.json", walker, {"poster.png": _tiny_png(), "body.glb": _minimal_glb()})
    puddle = {
        "schemaVersion": 1,
        "kind": "character",
        "id": "local.puddle",
        "label": "Puddle",
        "poster": "poster.png",
        "visual": {
            "format": "frames2d",
            "defaultAnchors": {"crown": [0.5, 0.28, 0, 1]},
            "activities": {
                "idle": {
                    "loop": True,
                    "frames": [
                        {
                            "durationMs": 700,
                            "shapes": [
                                {"shape": "ellipse", "cx": 0.5, "cy": 0.57, "rx": 0.28, "ry": 0.31, "fill": "#49B9AD"}
                            ],
                        }
                    ],
                }
            },
        },
        "slots": {"headwear": {"profile": "puddle.crown.v1", "format": "skinnedMesh3d", "skin": "PuddleSkin"}},
    }
    _install(mascot_root, "local.puddle.json", puddle, {"poster.png": _tiny_png()})

    snapshot = mascot_catalog.build_catalog(mascot_root)

    assert snapshot.items == ()
    assert sorted(snapshot.errors, key=lambda error: error["file"]) == [
        {"file": "local.clay-walker.json", "code": "invalid_slot_format", "field": "slots.headwear.format"},
        {"file": "local.puddle.json", "code": "invalid_slot_format", "field": "slots.headwear.format"},
    ]
