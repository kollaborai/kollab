"""Strict package discovery and bounded asset reads for engine mascots.

Mascot packages are data, never executable code. This module validates and
retains the exact bytes later returned by the asset route, so a replacement
cannot turn a validated path into a different response.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import struct
import threading
import zlib
from array import array
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from kollabor_config.config_utils import get_config_directory

MAX_ENTRIES = 256
MAX_MANIFEST_BYTES = 256 * 1024
MAX_GLB_BYTES = 8 * 1024 * 1024
MAX_POSTER_BYTES = 512 * 1024
# Up to four live characters with four textures each stay near 64 MiB of decoded texture memory.
MAX_TEXTURE_SIDE = 1024
MAX_CATALOG_ASSET_BYTES = 64 * 1024 * 1024
MAX_JSON_DEPTH = 48
_ID = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+$")
_ACTIVITIES = {
    "idle",
    "thinking",
    "speaking",
    "typing",
    "reading",
    "searching",
    "messaging",
    "tasking",
    "error",
    "waiting",
    "dreaming",
    "dance",
    "booting",
    "offline",
    "working",
}
_SLOTS = {"face", "eyes", "hair", "fur", "headwear", "eyewear", "clothing", "hands"}
_FORMATS = {"overlay2d", "coat", "mesh3d", "skinnedMesh3d", "gltf", "frames2d"}
_PROFILES = {"gem.crown.v1", "gem.face.v1", "gem.coat.v1"}
_SAFE_ASSET = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
_MAX_CACHED_ROOTS = 1  # a different root (another HOME or channel) always rebuilds
_CATALOGS: OrderedDict[str, MascotCatalog] = OrderedDict()
_CATALOG_LOCK = threading.RLock()


class MascotValidationError(ValueError):
    def __init__(self, code: str, field: str):
        super().__init__(f"{code}:{field}")
        self.code = code
        self.field = field


@dataclass(frozen=True)
class MascotCatalog:
    revision: str
    items: tuple[dict[str, Any], ...]
    errors: tuple[dict[str, str], ...]
    assets: dict[tuple[str, str, str], tuple[bytes, str]]
    contracts: dict[str, dict[str, Any]] = field(default_factory=dict)


def _fail(code: str, field: str) -> None:
    raise MascotValidationError(code, field)


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            _fail("duplicate_key", key[:80])
        out[key] = value
    return out


def _parse_json(data: bytes, field: str) -> Any:
    try:
        text = data.decode("utf-8", errors="strict")
        value = json.loads(text, object_pairs_hook=_object, parse_constant=lambda _: _fail("invalid_number", field))
    except MascotValidationError:
        raise
    except UnicodeDecodeError, ValueError:
        # ValueError covers JSONDecodeError and the integer digit limit (a 5,000-digit number).
        _fail("invalid_json", field)
    if _depth(value) > MAX_JSON_DEPTH:
        _fail("too_deep", field)
    try:
        # A lone surrogate ("\\ud800") parses, but no UTF-8 response can carry it.
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        _fail("invalid_json", field)
    return value


def _depth(value: Any) -> int:
    if isinstance(value, dict):
        return 1 + max((_depth(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(v) for v in value), default=0)
    return 0


def _keys(value: Any, allowed: set[str], field: str, required: set[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail("expected_object", field)
    extra = set(value) - allowed
    if extra:
        _fail("unknown_key", f"{field}.{sorted(extra)[0]}")
    missing = required - set(value)
    if missing:
        _fail("missing_key", f"{field}.{sorted(missing)[0]}")
    return value


def _finite(value: Any, field: str, low: float, high: float, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _fail("invalid_number", field)
    number = float(value)
    if number < low or number > high or (positive and number <= 0):
        _fail("out_of_range", field)
    return number


def _label(value: Any, field: str) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= 80):
        _fail("invalid_label", field)
    return value


def _color(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?", value):
        _fail("invalid_color", field)
    return value


def _safe_asset(value: Any, field: str, suffixes: set[str]) -> str:
    if not isinstance(value, str) or not _SAFE_ASSET.fullmatch(value) or value in {".", ".."}:
        _fail("invalid_asset_name", field)
    if Path(value).name != value or Path(value).suffix.lower() not in suffixes:
        _fail("invalid_asset_name", field)
    return value


def _validate_shapes(shapes: Any, field: str, normalized: bool = False) -> list[dict[str, Any]]:
    if not isinstance(shapes, list) or len(shapes) > 64:
        _fail("invalid_pose", field)
    out: list[dict[str, Any]] = []
    bound_low, bound_high = (0.0, 1.0) if normalized else (-2.0, 2.0)
    for index, shape in enumerate(shapes):
        at = f"{field}[{index}]"
        if not isinstance(shape, dict):
            _fail("invalid_shape", at)
        kind = shape.get("shape")
        if kind == "ellipse":
            _keys(shape, {"shape", "cx", "cy", "rx", "ry", "fill"}, at, {"shape", "cx", "cy", "rx", "ry", "fill"})
            for key in ("cx", "cy"):
                _finite(shape[key], f"{at}.{key}", bound_low, bound_high)
            for key in ("rx", "ry"):
                _finite(shape[key], f"{at}.{key}", 0, 2, positive=True)
        elif kind == "roundedRect":
            _keys(
                shape,
                {"shape", "x", "y", "width", "height", "radius", "fill"},
                at,
                {"shape", "x", "y", "width", "height", "radius", "fill"},
            )
            for key in ("x", "y"):
                _finite(shape[key], f"{at}.{key}", bound_low, bound_high)
            for key in ("width", "height"):
                _finite(shape[key], f"{at}.{key}", 0, 2, positive=True)
            _finite(shape["radius"], f"{at}.radius", 0, 2)
        elif kind == "polygon":
            _keys(shape, {"shape", "points", "fill"}, at, {"shape", "points", "fill"})
            points = shape["points"]
            if not isinstance(points, list) or not 3 <= len(points) <= 32:
                _fail("invalid_polygon", f"{at}.points")
            for point in points:
                if not isinstance(point, list) or len(point) != 2:
                    _fail("invalid_polygon", f"{at}.points")
                for coordinate in point:
                    _finite(coordinate, f"{at}.points", bound_low, bound_high)
        else:
            _fail("invalid_shape", f"{at}.shape")
        _color(shape["fill"], f"{at}.fill")
        out.append(shape)
    return out


def _validate_activity_map(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict) or "idle" not in value or len(value) > len(_ACTIVITIES):
        _fail("invalid_activities", field)
    out: dict[str, Any] = {}
    for activity, row in value.items():
        if activity not in _ACTIVITIES:
            _fail("invalid_activity", f"{field}.{activity}")
        if not isinstance(row, dict):
            _fail("invalid_activity", f"{field}.{activity}")
        _keys(row, {"clip", "loop"}, f"{field}.{activity}", {"loop"})
        if not isinstance(row["loop"], bool):
            _fail("invalid_activity", f"{field}.{activity}.loop")
        if "clip" in row and (not isinstance(row["clip"], str) or not row["clip"] or len(row["clip"]) > 128):
            _fail("invalid_activity", f"{field}.{activity}.clip")
        out[activity] = row
    return out


def _validate_visual(kind: str, visual: Any) -> tuple[dict[str, Any], dict[str, tuple[str, int]]]:
    assets: dict[str, tuple[str, int]] = {}
    if not isinstance(visual, dict):
        _fail("invalid_visual", "visual")
    fmt = visual.get("format")
    if fmt not in _FORMATS:
        _fail("invalid_format", "visual.format")
    if kind == "part":
        if fmt == "overlay2d":
            _keys(visual, {"format", "fit", "poses"}, "visual", {"format", "poses"})
            if "fit" in visual:
                fit = _keys(
                    visual["fit"],
                    {"band", "fit", "rise", "coat"},
                    "visual.fit",
                    {"band", "fit", "rise", "coat"},
                )
                _finite(fit["band"], "visual.fit.band", 0, 1, positive=True)
                _finite(fit["fit"], "visual.fit.fit", 0, 1, positive=True)
                _finite(fit["rise"], "visual.fit.rise", 0, 1, positive=True)
                if fit["coat"] not in {"perch", "press"}:
                    _fail("invalid_fit", "visual.fit.coat")
            poses = visual["poses"]
            if not isinstance(poses, dict) or "default" not in poses:
                _fail("invalid_pose", "visual.poses")
            if set(poses) - (_ACTIVITIES | {"default"}):
                _fail("invalid_activity", "visual.poses")
            for activity, shapes in poses.items():
                _validate_shapes(shapes, f"visual.poses.{activity}")
        elif fmt == "coat":
            _keys(visual, {"format", "preset", "color", "knobs"}, "visual", {"format", "preset"})
            if not isinstance(visual["preset"], str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", visual["preset"]):
                _fail("invalid_preset", "visual.preset")
            if "color" in visual:
                if visual["color"] != "gem" and (
                    not isinstance(visual["color"], list)
                    or len(visual["color"]) != 3
                    or any(type(c) is not int or not 0 <= c <= 255 for c in visual["color"])
                ):
                    _fail("invalid_color", "visual.color")
            if "knobs" in visual:
                knobs = _keys(visual["knobs"], set(visual["knobs"]), "visual.knobs")
                if len(knobs) > 16:
                    _fail("too_many_knobs", "visual.knobs")
                for name, number in knobs.items():
                    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
                        _fail("invalid_knob", f"visual.knobs.{name}")
                    _finite(number, f"visual.knobs.{name}", -10, 10)
        elif fmt in {"mesh3d", "skinnedMesh3d"}:
            _keys(visual, {"format", "model"}, "visual", {"format", "model"})
            visual["model"] = _safe_asset(visual["model"], "visual.model", {".glb"})
            assets["model"] = (visual["model"], MAX_GLB_BYTES)
        else:
            _fail("invalid_format", "visual.format")
    else:
        if fmt == "gltf":
            _keys(
                visual, {"format", "model", "frame", "activities"}, "visual", {"format", "model", "frame", "activities"}
            )
            visual["model"] = _safe_asset(visual["model"], "visual.model", {".glb"})
            assets["model"] = (visual["model"], MAX_GLB_BYTES)
            frame = _keys(visual["frame"], {"center", "size"}, "visual.frame", {"center", "size"})
            if (
                not isinstance(frame["center"], list)
                or len(frame["center"]) != 3
                or not isinstance(frame["size"], list)
                or len(frame["size"]) != 3
            ):
                _fail("invalid_frame", "visual.frame")
            for n in frame["center"]:
                _finite(n, "visual.frame.center", -1000, 1000)
            for n in frame["size"]:
                _finite(n, "visual.frame.size", 0, 1000, positive=True)
            _validate_activity_map(visual["activities"], "visual.activities")
        elif fmt == "frames2d":
            _keys(
                visual, {"format", "activities", "defaultAnchors"}, "visual", {"format", "activities", "defaultAnchors"}
            )
            anchors = _keys(visual["defaultAnchors"], set(visual["defaultAnchors"]), "visual.defaultAnchors")
            if len(anchors) > 32 or any(not isinstance(k, str) or not k for k in anchors):
                _fail("invalid_anchors", "visual.defaultAnchors")
            for name, value in anchors.items():
                _anchor(value, f"visual.defaultAnchors.{name}")
            activities = visual["activities"]
            if not isinstance(activities, dict) or "idle" not in activities or len(activities) > len(_ACTIVITIES):
                _fail("invalid_activities", "visual.activities")
            for activity, sequence in activities.items():
                if activity not in _ACTIVITIES or not isinstance(sequence, dict):
                    _fail("invalid_activity", f"visual.activities.{activity}")
                _keys(sequence, {"loop", "frames"}, f"visual.activities.{activity}", {"loop", "frames"})
                if (
                    not isinstance(sequence["loop"], bool)
                    or not isinstance(sequence["frames"], list)
                    or not 1 <= len(sequence["frames"]) <= 60
                ):
                    _fail("invalid_frames", f"visual.activities.{activity}")
                total_ms = 0
                for index, frame in enumerate(sequence["frames"]):
                    at = f"visual.activities.{activity}.frames[{index}]"
                    _keys(frame, {"durationMs", "shapes", "anchors"}, at, {"durationMs", "shapes"})
                    duration = frame["durationMs"]
                    if type(duration) is not int or not 33 <= duration <= 2000:
                        _fail("invalid_duration", f"{at}.durationMs")
                    total_ms += duration
                    _validate_shapes(frame["shapes"], f"{at}.shapes", normalized=True)
                    for anchor, value in _keys(
                        frame.get("anchors", {}), set(frame.get("anchors", {})), f"{at}.anchors"
                    ).items():
                        if anchor not in anchors:
                            _fail("unknown_anchor", f"{at}.anchors.{anchor}")
                        _anchor(value, f"{at}.anchors.{anchor}")
                if total_ms > 30_000:
                    _fail("sequence_too_long", f"visual.activities.{activity}")
        else:
            _fail("invalid_format", "visual.format")
    return visual, assets


def _anchor(value: Any, field: str) -> None:
    if not isinstance(value, list) or len(value) != 4:
        _fail("invalid_anchor", field)
    _finite(value[0], field, 0, 1)
    _finite(value[1], field, 0, 1)
    _finite(value[2], field, -math.tau * 4, math.tau * 4)
    _finite(value[3], field, 0, 8, positive=True)


def _validate_manifest(
    raw: Any,
    relative: str,
    asset_read: Callable[[str, str, int], bytes],
    allow_reserved_ids: bool = False,
) -> tuple[dict[str, Any], dict[str, tuple[bytes, str]], dict[str, Any]]:
    _keys(
        raw,
        {"schemaVersion", "kind", "id", "label", "slot", "profile", "visual", "poster", "slots"},
        "manifest",
        {"schemaVersion", "kind", "id", "label", "visual"},
    )
    if raw["schemaVersion"] != 1 or type(raw["schemaVersion"]) is not int:
        _fail("unsupported_schema", "schemaVersion")
    kind = raw["kind"]
    if kind not in {"part", "character"}:
        _fail("invalid_kind", "kind")
    item_id = raw["id"]
    if (
        not isinstance(item_id, str)
        or not _ID.fullmatch(item_id)
        or len(item_id) > 64
        or (not allow_reserved_ids and item_id.startswith("kollab."))
    ):
        _fail("invalid_id", "id")
    if not relative.endswith(f"/{item_id}.json"):
        _fail("filename_mismatch", "id")
    _label(raw["label"], "label")
    file_assets: dict[str, tuple[bytes, str]] = {}
    visual, visual_assets = _validate_visual(kind, raw["visual"])
    if kind == "part":
        _keys(
            raw,
            {"schemaVersion", "kind", "id", "label", "slot", "profile", "visual"},
            "manifest",
            {"schemaVersion", "kind", "id", "label", "slot", "profile", "visual"},
        )
        if raw["slot"] not in _SLOTS:
            _fail("invalid_slot", "slot")
        profile = raw["profile"]
        if not isinstance(profile, str) or not re.fullmatch(r"[a-z][a-z0-9.-]{1,63}", profile):
            _fail("invalid_profile", "profile")
        gem_profile_contract = {
            "gem.crown.v1": ({"headwear"}, "overlay2d"),
            "gem.face.v1": ({"face", "eyes", "eyewear"}, "overlay2d"),
            "gem.coat.v1": ({"hair", "fur"}, "coat"),
        }
        expected = gem_profile_contract.get(profile)
        if expected and (raw["slot"] not in expected[0] or visual["format"] != expected[1]):
            _fail("profile_slot_mismatch", "profile")
        if profile == "gem.crown.v1" and "fit" not in visual:
            _fail("missing_key", "visual.fit")
    else:
        _keys(
            raw,
            {"schemaVersion", "kind", "id", "label", "poster", "visual", "slots"},
            "manifest",
            {"schemaVersion", "kind", "id", "label", "poster", "visual"},
        )
        poster = _safe_asset(raw["poster"], "poster", {".png", ".jpg", ".jpeg"})
        poster_data = asset_read(item_id, poster, MAX_POSTER_BYTES)
        poster_mime = validate_poster(poster_data, poster)
        file_assets["poster"] = (poster_data, poster_mime)
        slots = raw.get("slots", {})
        if not isinstance(slots, dict) or len(slots) > len(_SLOTS):
            _fail("invalid_slots", "slots")
        for slot, spec in slots.items():
            if slot not in _SLOTS:
                _fail("invalid_slot", f"slots.{slot}")
            _keys(spec, {"profile", "format", "anchor", "layer", "skin"}, f"slots.{slot}", {"profile", "format"})
            if not isinstance(spec["profile"], str) or not re.fullmatch(r"[a-z][a-z0-9.-]{1,63}", spec["profile"]):
                _fail("invalid_profile", f"slots.{slot}.profile")
            # A glTF character draws only 3D parts and a frames2d character only flat ones.
            drawn = {"gltf": {"mesh3d", "skinnedMesh3d"}, "frames2d": {"overlay2d"}}.get(raw["visual"]["format"], set())
            if spec["format"] not in drawn:
                _fail("invalid_slot_format", f"slots.{slot}.format")
            if spec["format"] == "overlay2d":
                anchor = spec.get("anchor")
                if not isinstance(anchor, str) or not anchor:
                    _fail("invalid_anchor", f"slots.{slot}.anchor")
                if raw["visual"]["format"] == "frames2d" and anchor not in raw["visual"].get("defaultAnchors", {}):
                    _fail("invalid_anchor", f"slots.{slot}.anchor")
                if "layer" not in spec:
                    _fail("missing_key", f"slots.{slot}.layer")
            if spec["format"] == "skinnedMesh3d" and (
                not isinstance(spec.get("skin"), str) or not spec["skin"]
            ):
                _fail("invalid_skin", f"slots.{slot}.skin")
            if "layer" in spec and spec["layer"] not in {"behind", "front"}:
                _fail("invalid_layer", f"slots.{slot}.layer")
    model_info: dict[str, Any] = {"nodes": set(), "clips": set(), "skins": {}}
    for role, (filename, limit) in visual_assets.items():
        data = asset_read(raw["id"], filename, limit)
        mime = "model/gltf-binary"
        if filename.lower().endswith(".glb"):
            model_info = validate_glb(data)
        file_assets[role] = (data, mime)
    if kind == "part" and visual["format"] == "skinnedMesh3d":
        if len(model_info["skins"]) != 1 or model_info["clips"] or not model_info["skinnedNodes"]:
            _fail("invalid_skinned_part", "visual.model")
    if kind == "character":
        if visual["format"] == "gltf":
            for activity, row in visual["activities"].items():
                clip = row.get("clip")
                if not clip:
                    _fail("missing_clip", f"visual.activities.{activity}.clip")
                if clip and clip not in model_info["clips"]:
                    _fail("missing_clip", f"visual.activities.{activity}.clip")
        for slot, spec in raw.get("slots", {}).items():
            if spec["format"] == "mesh3d":
                # A non-empty node name, as overlay2d anchors are: the host never anchors on "".
                anchor = spec.get("anchor")
                if not isinstance(anchor, str) or not anchor or anchor not in model_info["nodes"]:
                    _fail("invalid_anchor", f"slots.{slot}.anchor")
            if spec["format"] == "skinnedMesh3d" and spec["skin"] not in model_info["usedSkins"]:
                _fail("invalid_skin", f"slots.{slot}.skin")
    return raw, file_assets, model_info


# glTF 2.0 core vertex attributes: accessor types and component types (5121 unsigned byte, 5123 unsigned short,
# 5126 float), and whether an integer kind must be normalized. Names starting with "_" are the file's own.
_VERTEX_ATTRIBUTES: dict[str, tuple[set[str], set[int], bool]] = {
    "POSITION": ({"VEC3"}, {5126}, False),
    "NORMAL": ({"VEC3"}, {5126}, False),
    "TANGENT": ({"VEC4"}, {5126}, False),
    "TEXCOORD": ({"VEC2"}, {5126, 5121, 5123}, True),
    "COLOR": ({"VEC3", "VEC4"}, {5126, 5121, 5123}, True),
    "JOINTS": ({"VEC4"}, {5121, 5123}, False),
    "WEIGHTS": ({"VEC4"}, {5126, 5121, 5123}, True),
}


def _loaded_values(
    accessor: dict[str, Any],
    views: list[dict[str, Any]],
    bin_chunk: bytes,
    code: str,
    width: int,
    sparse_positions: tuple[int, ...],
) -> array:
    """An accessor's values as three.js loads them: the view's data (zeros without one), sparse overrides applied.

    code is the struct and array letter of one component (f, B, H or I); width is components per element.
    """
    count, size = accessor["count"], struct.calcsize(f"<{code}")
    values = array(code, [0]) * (count * width)
    if "bufferView" in accessor:
        view = views[accessor["bufferView"]]
        stride = view.get("byteStride", size * width)
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        for sample in range(count):
            element = struct.unpack_from(f"<{width}{code}", bin_chunk, start + sample * stride)
            values[sample * width : (sample + 1) * width] = array(code, element)
    if sparse_positions:
        ref = accessor["sparse"]["values"]
        start = views[ref["bufferView"]].get("byteOffset", 0) + ref.get("byteOffset", 0)
        overrides = struct.unpack_from(f"<{len(sparse_positions) * width}{code}", bin_chunk, start)
        for order, sample in enumerate(sparse_positions):
            values[sample * width : (sample + 1) * width] = array(code, overrides[order * width : (order + 1) * width])
    return values


def _check_vertex_attributes(
    attributes: dict[str, Any],
    targets: list[dict[str, Any]],
    accessors: list[dict[str, Any]],
    float_bounds: dict[int, tuple[list[float], list[float]]],
) -> None:
    """Each core attribute has its glTF accessor shape and the POSITION vertex count; bone influences are one set."""
    position = accessors[attributes["POSITION"]]
    count = position["count"]
    # three.js sizes a mesh's bounding box and sphere from declared POSITION bounds (its own and its morph
    # targets'), and culls by them: declared bounds must be the data's, sparse overrides applied, to float
    # precision. Without them three.js measures the data itself.
    for index in [attributes["POSITION"], *(target["POSITION"] for target in targets if "POSITION" in target)]:
        declared_bounds = (accessors[index].get("min"), accessors[index].get("max"))
        for declared, actual in zip(declared_bounds, float_bounds.get(index, ())):
            if declared is not None and any(
                abs(bound - value) > 1e-4 * max(1.0, abs(value)) for bound, value in zip(declared, actual)
            ):
                _fail("invalid_accessor", "visual.model")
    # Morph targets move the same vertices, in the attributes three.js loads: three-float POSITION and NORMAL
    # offsets (POSITION with bounds) and COLOR_0 offsets as floats or normalized byte or short integers. glTF also
    # allows TANGENT, TEXCOORD_n and other COLOR_n targets, but three.js leaves them out, so they are refused.
    target_types = {"POSITION": {"VEC3"}, "NORMAL": {"VEC3"}, "COLOR_0": {"VEC3", "VEC4"}}
    for target in targets:
        for name, index in target.items():
            accessor = accessors[index]
            component = accessor["componentType"]
            if (
                accessor["type"] not in target_types.get(name, ())
                or accessor["count"] != count
                or not (
                    component == 5126
                    or (name == "COLOR_0" and component in {5120, 5121, 5122, 5123} and accessor.get("normalized"))
                )
                or (name == "POSITION" and not {"min", "max"} <= set(accessor))
            ):
                _fail("invalid_mesh", "visual.model")
    for name, index in attributes.items():
        accessor = accessors[index]
        if accessor["count"] != count:
            _fail("invalid_mesh", "visual.model")
        semantic = name.rsplit("_", 1)[0] if name[-1:].isdigit() else name
        rule = _VERTEX_ATTRIBUTES.get(semantic)
        if rule is None:
            continue
        types, components, normalized = rule
        if accessor["type"] not in types or accessor["componentType"] not in components:
            _fail("invalid_mesh", "visual.model")
        # Integer kinds of TEXCOORD, COLOR and WEIGHTS are normalized; joint indices and floats never are.
        if accessor.get("normalized", False) is not (normalized and accessor["componentType"] != 5126):
            _fail("invalid_mesh", "visual.model")
        # The web host draws four bone influences per vertex, from set 0 only; JOINTS_0 pairs with WEIGHTS_0.
        if semantic in {"JOINTS", "WEIGHTS"} and (
            name != f"{semantic}_0" or not {"JOINTS_0", "WEIGHTS_0"} <= set(attributes)
        ):
            _fail("invalid_mesh", "visual.model")


def validate_glb(data: bytes) -> dict[str, Any]:
    """Validate the bounded GLB container and its self-contained glTF references."""
    if len(data) < 20 or len(data) > MAX_GLB_BYTES:
        _fail("invalid_glb", "visual.model")
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or total != len(data):
        _fail("invalid_glb", "visual.model")
    offset, json_chunk, bin_chunk = 12, None, None
    while offset < total:
        if offset + 8 > total:
            _fail("invalid_glb", "visual.model")
        length, chunk_type = struct.unpack_from("<I4s", data, offset)
        offset += 8
        if length % 4 or length > total - offset:
            _fail("invalid_glb", "visual.model")
        chunk = data[offset : offset + length]
        if chunk_type == b"JSON" and json_chunk is None:
            json_chunk = chunk
        elif chunk_type == b"BIN\x00" and bin_chunk is None and json_chunk is not None:
            bin_chunk = chunk
        else:
            _fail("invalid_glb", "visual.model")
        offset += length
    if offset != total or json_chunk is None or bin_chunk is None:
        _fail("invalid_glb", "visual.model")
    gltf = _parse_json(json_chunk.rstrip(b" \t\r\n\x00"), "visual.model")
    if not isinstance(gltf, dict):
        _fail("invalid_gltf", "visual.model")
    allowed_top = {
        "asset",
        "scene",
        "scenes",
        "nodes",
        "meshes",
        "accessors",
        "bufferViews",
        "buffers",
        "skins",
        "animations",
        "materials",
        "textures",
        "images",
        "samplers",
        "cameras",
        "extensionsUsed",
        "extensionsRequired",
        "extensions",
        "extras",
    }
    if set(gltf) - allowed_top or not isinstance(gltf.get("asset"), dict) or gltf["asset"].get("version") != "2.0":
        _fail("invalid_gltf", "visual.model")
    if gltf.get("cameras"):
        _fail("invalid_scene", "visual.model")
    allowed_extensions = {"KHR_materials_unlit"}
    if (
        set(gltf.get("extensionsUsed", [])) - allowed_extensions
        or set(gltf.get("extensionsRequired", [])) - allowed_extensions
    ):
        _fail("unsupported_extension", "visual.model")
    scenes, nodes = gltf.get("scenes"), gltf.get("nodes")
    if not isinstance(scenes, list) or len(scenes) != 1 or not isinstance(nodes, list) or len(nodes) > 128:
        _fail("invalid_scene", "visual.model")
    if gltf.get("scene", 0) != 0:
        _fail("invalid_scene", "visual.model")
    if not isinstance(gltf.get("buffers"), list) or len(gltf["buffers"]) != 1 or "uri" in gltf["buffers"][0]:
        _fail("external_resource", "visual.model")
    if type(gltf["buffers"][0].get("byteLength")) is not int or gltf["buffers"][0]["byteLength"] > MAX_GLB_BYTES:
        _fail("invalid_buffer", "visual.model")
    buffer_length = gltf["buffers"][0]["byteLength"]
    if buffer_length < 0 or buffer_length > len(bin_chunk):
        _fail("invalid_buffer", "visual.model")

    def no_uris(value: Any) -> None:
        if isinstance(value, dict):
            if "uri" in value:
                _fail("external_resource", "visual.model")
            for child in value.values():
                no_uris(child)
        elif isinstance(value, list):
            for child in value:
                no_uris(child)

    no_uris(gltf)
    views = gltf.get("bufferViews", [])
    if not isinstance(views, list) or len(views) > 4096:
        _fail("invalid_buffer_view", "visual.model")
    for view in views:
        if not isinstance(view, dict) or set(view) - {
            "buffer",
            "byteOffset",
            "byteLength",
            "byteStride",
            "target",
            "name",
            "extensions",
            "extras",
        }:
            _fail("invalid_buffer_view", "visual.model")
        if view.get("buffer") != 0 or type(view.get("byteLength")) is not int or view["byteLength"] < 0:
            _fail("invalid_buffer_view", "visual.model")
        if "byteStride" in view and (
            type(view["byteStride"]) is not int
            or not 4 <= view["byteStride"] <= 252
            or view["byteStride"] % 4
        ):
            _fail("invalid_buffer_view", "visual.model")
        byte_offset = view.get("byteOffset", 0)
        if type(byte_offset) is not int or byte_offset < 0 or byte_offset + view["byteLength"] > buffer_length:
            _fail("invalid_buffer_view", "visual.model")
    accessors = gltf.get("accessors", [])
    if not isinstance(accessors, list) or len(accessors) > 8192:
        _fail("invalid_accessor", "visual.model")
    component_bytes = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
    type_width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
    total_accessor_values = 0
    sparse_indices: dict[int, tuple[int, ...]] = {}
    vertex_accessors: set[int] = set()
    nonvertex_accessors: set[int] = set()
    nonvertex_views: set[int] = set()
    scalar_ranges: dict[int, tuple[float, float]] = {}  # float SCALAR accessor -> (lowest, highest) value in the data
    float_bounds: dict[int, tuple[list[float], list[float]]] = {}  # float accessor -> per-component min, max
    uint_highest: dict[int, int] = {}  # unsigned SCALAR or VEC4 accessor -> its largest loaded value
    for accessor_index, accessor in enumerate(accessors):
        if not isinstance(accessor, dict) or set(accessor) - {
            "bufferView",
            "byteOffset",
            "componentType",
            "normalized",
            "count",
            "type",
            "min",
            "max",
            "sparse",
            "name",
            "extensions",
            "extras",
        }:
            _fail("invalid_accessor", "visual.model")
        component_type, count, data_type = accessor.get("componentType"), accessor.get("count"), accessor.get("type")
        if (
            component_type not in component_bytes
            or type(count) is not int
            or count < 1
            or count > 1_000_000
            or data_type not in type_width
            # glTF: normalized is a boolean, and true only for byte and short integers.
            or type(accessor.get("normalized", False)) is not bool
            or (accessor.get("normalized") is True and component_type not in {5120, 5121, 5122, 5123})
        ):
            _fail("invalid_accessor", "visual.model")
        total_accessor_values += count * type_width[data_type]
        if total_accessor_values > 1_000_000:
            _fail("too_many_accessor_values", "visual.model")
        if "bufferView" in accessor:
            view_index = accessor["bufferView"]
            if type(view_index) is not int or not 0 <= view_index < len(views):
                _fail("invalid_accessor", "visual.model")
            stride = views[view_index].get("byteStride", component_bytes[component_type] * type_width[data_type])
            if type(stride) is not int or stride < component_bytes[component_type] * type_width[data_type]:
                _fail("invalid_accessor", "visual.model")
            offset_in_view = accessor.get("byteOffset", 0)
            if (
                type(offset_in_view) is not int
                or offset_in_view < 0
                or (views[view_index].get("byteOffset", 0) + offset_in_view) % component_bytes[component_type]
                or offset_in_view + (count - 1) * stride + component_bytes[component_type] * type_width[data_type]
                > views[view_index]["byteLength"]
            ):
                _fail("invalid_accessor", "visual.model")
        sparse_positions: tuple[int, ...] = ()  # the elements a sparse accessor overrides, in rising order
        if "sparse" in accessor:
            sparse = accessor["sparse"]
            if (
                not isinstance(sparse, dict)
                or set(sparse) != {"count", "indices", "values"}
                or type(sparse["count"]) is not int
                or not 1 <= sparse["count"] <= count
            ):
                _fail("invalid_accessor", "visual.model")
            index_bytes = {5121: 1, 5123: 2, 5125: 4}
            sizes = {
                "indices": index_bytes.get(sparse["indices"].get("componentType"), 0)
                if isinstance(sparse["indices"], dict)
                else 0,
                "values": component_bytes[component_type] * type_width[data_type],
            }
            for key in ("indices", "values"):
                ref = sparse[key]
                offset = ref.get("byteOffset", 0) if isinstance(ref, dict) else -1
                if (
                    not isinstance(ref, dict)
                    or type(ref.get("bufferView")) is not int
                    or not 0 <= ref["bufferView"] < len(views)
                    or not sizes[key]
                    or type(offset) is not int
                    or offset < 0
                    or offset + sparse["count"] * sizes[key] > views[ref["bufferView"]]["byteLength"]
                ):
                    _fail("invalid_accessor", "visual.model")
            nonvertex_views.update(sparse[key]["bufferView"] for key in ("indices", "values"))
            indices = sparse["indices"]
            start = views[indices["bufferView"]].get("byteOffset", 0) + indices.get("byteOffset", 0)
            fmt = "<" + {1: "B", 2: "H", 4: "I"}[sizes["indices"]] * sparse["count"]
            sparse_positions = struct.unpack_from(fmt, bin_chunk, start)
            if any(b <= a for a, b in zip(sparse_positions, sparse_positions[1:])) or sparse_positions[-1] >= count:
                _fail("invalid_accessor", "visual.model")  # strictly increasing, inside the accessor
        sparse_indices[accessor_index] = sparse_positions
        if "min" in accessor or "max" in accessor:
            for bound in (accessor.get("min", []), accessor.get("max", [])):
                if not isinstance(bound, list) or len(bound) != type_width[data_type]:
                    _fail("invalid_accessor", "visual.model")
                for number in bound:
                    _finite(number, "visual.model.accessors", -1e30, 1e30)
        if component_type == 5126:
            width = type_width[data_type]
            values = _loaded_values(accessor, views, bin_chunk, "f", width, sparse_positions)
            if not all(map(math.isfinite, values)):
                _fail("invalid_binary_number", "visual.model")
            lows = [min(values[component::width]) for component in range(width)]
            highs = [max(values[component::width]) for component in range(width)]
            float_bounds[accessor_index] = (lows, highs)
            if data_type == "SCALAR" and "sparse" not in accessor:
                scalar_ranges[accessor_index] = (lows[0], highs[0])
        if data_type in {"SCALAR", "VEC4"} and component_type in {5121, 5123, 5125}:
            code = {5121: "B", 5123: "H", 5125: "I"}[component_type]
            values = _loaded_values(accessor, views, bin_chunk, code, type_width[data_type], sparse_positions)
            uint_highest[accessor_index] = max(values)
    for image in gltf.get("images", []):
        if (
            "uri" in image
            or not isinstance(image.get("bufferView"), int)
            or image.get("mimeType") not in {"image/png", "image/jpeg"}
        ):
            _fail("external_resource", "visual.model")
        view_index = image["bufferView"]
        if type(view_index) is not int or not 0 <= view_index < len(views):
            _fail("invalid_image", "visual.model")
        nonvertex_views.add(view_index)
        image_view = views[view_index]
        start = image_view.get("byteOffset", 0)
        image_bytes = bin_chunk[start : start + image_view["byteLength"]]
        image_name = "embedded.png" if image["mimeType"] == "image/png" else "embedded.jpg"
        try:  # the poster checks, with a texture's own size cap and names
            validate_poster(image_bytes, image_name, max_side=MAX_TEXTURE_SIDE, max_bytes=None)  # GLB cap applies
        except MascotValidationError as exc:
            _fail("texture_dimensions" if exc.code == "poster_dimensions" else "invalid_texture", "visual.model")
    if len(gltf.get("textures", [])) > 4 or len(gltf.get("images", [])) > 4:
        _fail("too_many_textures", "visual.model")
    images, samplers = gltf.get("images", []), gltf.get("samplers", [])
    if not isinstance(images, list) or not isinstance(samplers, list):
        _fail("invalid_texture", "visual.model")
    for texture in gltf.get("textures", []):
        if not isinstance(texture, dict) or set(texture) - {"sampler", "source", "name", "extensions", "extras"}:
            _fail("invalid_texture", "visual.model")
        if type(texture.get("source")) is not int or not 0 <= texture["source"] < len(images):
            _fail("invalid_texture", "visual.model")
        if "sampler" in texture and (
            type(texture["sampler"]) is not int or not 0 <= texture["sampler"] < len(samplers)
        ):
            _fail("invalid_texture", "visual.model")
    materials = gltf.get("materials", [])
    if not isinstance(materials, list) or len(materials) > 64 or not all(isinstance(m, dict) for m in materials):
        _fail("invalid_material", "visual.model")
    for reference in _texture_references(materials):
        if (
            not isinstance(reference, dict)
            or type(reference.get("index")) is not int
            or not 0 <= reference["index"] < len(gltf.get("textures", []))
        ):
            _fail("invalid_material", "visual.model")
    meshes = gltf.get("meshes", [])
    if not isinstance(meshes, list) or len(meshes) > 128:
        _fail("invalid_mesh", "visual.model")
    mesh_triangles: list[int] = []
    mesh_targets: list[int] = []  # morph targets of each mesh, for its weights and weight keyframes
    for mesh in meshes:
        if not isinstance(mesh, dict) or not isinstance(mesh.get("primitives"), list):
            _fail("invalid_mesh", "visual.model")
        mesh_triangles.append(0)
        for primitive in mesh["primitives"]:
            if not isinstance(primitive, dict) or set(primitive) - {
                "attributes", "indices", "material", "mode", "targets", "extensions", "extras"
            }:
                _fail("invalid_mesh", "visual.model")
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict) or "POSITION" not in attributes:
                _fail("invalid_mesh", "visual.model")
            if "material" in primitive and (
                type(primitive["material"]) is not int or not 0 <= primitive["material"] < len(materials)
            ):
                _fail("invalid_mesh", "visual.model")
            targets = primitive.get("targets", [])
            if not isinstance(targets, list) or not all(isinstance(target, dict) for target in targets):
                _fail("invalid_mesh", "visual.model")
            for reference in [*attributes.values(), *(value for target in targets for value in target.values())]:
                if type(reference) is not int or not 0 <= reference < len(accessors):
                    _fail("invalid_mesh", "visual.model")
            vertex_accessors.update(attributes.values())
            vertex_accessors.update(value for target in targets for value in target.values())
            position = attributes["POSITION"]
            if type(position) is not int or not 0 <= position < len(accessors):
                _fail("invalid_mesh", "visual.model")
            _check_vertex_attributes(attributes, targets, accessors, float_bounds)
            vertex_count = accessors[position]["count"]
            element_count = vertex_count
            if "indices" in primitive:
                index = primitive["indices"]
                if type(index) is not int or not 0 <= index < len(accessors):
                    _fail("invalid_mesh", "visual.model")
                nonvertex_accessors.add(index)
                # glTF: unsigned SCALAR integers (sparse overrides applied) naming this primitive's vertices,
                # never the type's largest value (kept for primitive restart).
                indices = accessors[index]
                if (
                    indices["type"] != "SCALAR"
                    or indices.get("normalized", False)
                    or index not in uint_highest
                    or uint_highest[index] >= min(vertex_count, 256 ** component_bytes[indices["componentType"]] - 1)
                ):
                    _fail("invalid_mesh", "visual.model")
                element_count = indices["count"]
            mode = primitive.get("mode", 4)
            if mode not in {4, 5, 6}:
                _fail("invalid_primitive_mode", "visual.model")
            if mode == 4 and element_count % 3:
                _fail("invalid_mesh", "visual.model")  # a triangle list holds whole triangles
            triangles = max(0, element_count - (2 if mode in {5, 6} else 0))
            mesh_triangles[-1] += triangles // (1 if mode in {5, 6} else 3)
        target_counts = {len(primitive.get("targets", [])) for primitive in mesh["primitives"]}
        mesh_targets.append(max(target_counts, default=0))
        weights = mesh.get("weights", [0] * mesh_targets[-1])
        if len(target_counts) > 1 or not isinstance(weights, list) or len(weights) != mesh_targets[-1]:
            _fail("invalid_mesh", "visual.model")
        for weight in weights:
            _finite(weight, "visual.model.meshes.weights", -1e30, 1e30)
    skins = gltf.get("skins", [])
    if not isinstance(skins, list) or len(skins) > 16:
        _fail("invalid_skin", "visual.model")
    skin_names: set[str] = set()
    skin_contracts: dict[str, dict[str, Any]] = {}
    for skin in skins:
        allowed_skin_keys = {"inverseBindMatrices", "skeleton", "joints", "name", "extensions", "extras"}
        if not isinstance(skin, dict) or set(skin) - allowed_skin_keys:
            _fail("invalid_skin", "visual.model")
        joints = skin.get("joints")
        if not isinstance(joints, list) or not 1 <= len(joints) <= 64 or len(set(joints)) != len(joints):
            _fail("invalid_skin", "visual.model")
        if any(type(joint) is not int or not 0 <= joint < len(nodes) for joint in joints):
            _fail("invalid_skin", "visual.model")
        if "skeleton" in skin and (type(skin["skeleton"]) is not int or not 0 <= skin["skeleton"] < len(nodes)):
            _fail("invalid_skin", "visual.model")
        skin_name = skin.get("name")
        if not isinstance(skin_name, str) or not skin_name or skin_name in skin_names:
            _fail("invalid_skin", "visual.model")
        skin_names.add(skin_name)
        if "inverseBindMatrices" in skin and (
            type(skin["inverseBindMatrices"]) is not int
            or not 0 <= skin["inverseBindMatrices"] < len(accessors)
            or accessors[skin["inverseBindMatrices"]]["type"] != "MAT4"
            or accessors[skin["inverseBindMatrices"]]["componentType"] != 5126
            or accessors[skin["inverseBindMatrices"]]["count"] < len(joints)  # glTF: at least one per joint
            or "bufferView" not in accessors[skin["inverseBindMatrices"]]
        ):
            _fail("invalid_skin", "visual.model")
        if "inverseBindMatrices" in skin:
            nonvertex_accessors.add(skin["inverseBindMatrices"])
        joint_names: list[str] = []
        joint_rest: dict[str, tuple[Any, ...]] = {}
        for joint in joints:
            joint_node = nodes[joint]
            joint_name = joint_node.get("name")
            if not isinstance(joint_name, str) or not joint_name:
                _fail("invalid_skin", "visual.model")
            joint_names.append(joint_name)
            joint_rest[joint_name] = (
                tuple(joint_node.get("matrix", ())),
                tuple(joint_node.get("translation", (0, 0, 0))),
                tuple(joint_node.get("rotation", (0, 0, 0, 1))),
                tuple(joint_node.get("scale", (1, 1, 1))),
            )
        if len(set(joint_names)) != len(joint_names):
            _fail("invalid_skin", "visual.model")
        bind_matrices: dict[str, tuple[float, ...]] = {}
        if "inverseBindMatrices" in skin:
            accessor = accessors[skin["inverseBindMatrices"]]
            if "sparse" in accessor or "bufferView" not in accessor:  # bind poses are compared from dense data
                _fail("invalid_skin", "visual.model")
            view = views[accessor["bufferView"]]
            byte_start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
            stride = view.get("byteStride", 64)
            if type(stride) is not int or stride < 64:
                _fail("invalid_skin", "visual.model")
            for index, joint_name in enumerate(joint_names):
                bind_matrices[joint_name] = tuple(
                    struct.unpack_from("<16f", bin_chunk, byte_start + index * stride)
                )
        else:
            identity = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
            bind_matrices = {joint_name: identity for joint_name in joint_names}
        skin_contracts[skin_name] = {
            "joints": frozenset(joint_names),
            "rest": joint_rest,
            "inverseBind": bind_matrices,
        }
    animations = gltf.get("animations", [])
    if not isinstance(animations, list) or len(animations) > 16:
        _fail("invalid_animation", "visual.model")
    clip_names: set[str] = set()
    animation_samples = 0
    for animation in animations:
        if not isinstance(animation, dict) or set(animation) - {"channels", "samplers", "name", "extensions", "extras"}:
            _fail("invalid_animation", "visual.model")
        name = animation.get("name")
        if not isinstance(name, str) or not name or name in clip_names:
            _fail("duplicate_clip_name", "visual.model")
        clip_names.add(name)
        samplers_for_clip = animation.get("samplers")
        channels = animation.get("channels")
        if not isinstance(samplers_for_clip, list) or not isinstance(channels, list):
            _fail("invalid_animation", "visual.model")
        # Unused samplers can still refer to accessors and must not give a vertex view another role.
        for sampler in samplers_for_clip:
            if isinstance(sampler, dict):
                nonvertex_accessors.update(
                    ref for key in ("input", "output")
                    if type(ref := sampler.get(key)) is int and 0 <= ref < len(accessors)
                )
        driven: set[tuple[int, str]] = set()  # (node, path): glTF lets one channel drive each node property
        for channel in channels:
            if not isinstance(channel, dict) or set(channel) - {"sampler", "target", "extensions", "extras"}:
                _fail("invalid_animation", "visual.model")
            sampler_index = channel.get("sampler")
            target = channel.get("target")
            if (
                type(sampler_index) is not int
                or not 0 <= sampler_index < len(samplers_for_clip)
                or not isinstance(target, dict)
                or target.get("path") not in {"translation", "rotation", "scale", "weights"}
                or type(target.get("node")) is not int
                or not 0 <= target["node"] < len(nodes)
            ):
                _fail("invalid_animation", "visual.model")
            sampler = samplers_for_clip[sampler_index]
            sampler_keys = {"input", "output", "interpolation", "extensions", "extras"}
            if not isinstance(sampler, dict) or set(sampler) - sampler_keys:
                _fail("invalid_animation", "visual.model")
            input_index, output_index = sampler.get("input"), sampler.get("output")
            if (
                type(input_index) is not int
                or type(output_index) is not int
                or not 0 <= input_index < len(accessors)
                or not 0 <= output_index < len(accessors)
                or accessors[input_index]["componentType"] != 5126
                or accessors[input_index]["type"] != "SCALAR"
            ):
                _fail("invalid_animation", "visual.model")
            nonvertex_accessors.update((input_index, output_index))
            # Times and values both cost, and the budget comes first: many times with one value still count.
            animation_samples += max(accessors[input_index]["count"], accessors[output_index]["count"])
            if animation_samples > 20_000:
                _fail("too_many_animation_samples", "visual.model")
            path, output = target["path"], accessors[output_index]
            if (target["node"], path) in driven:
                _fail("invalid_animation", "visual.model")
            driven.add((target["node"], path))
            interpolation = sampler.get("interpolation", "LINEAR")
            node_mesh = nodes[target["node"]].get("mesh") if isinstance(nodes[target["node"]], dict) else None
            values_per_key = (3 if interpolation == "CUBICSPLINE" else 1) * (
                (mesh_targets[node_mesh] if type(node_mesh) is int and 0 <= node_mesh < len(mesh_targets) else 0)
                if path == "weights"
                else 1
            )
            # Translation and scale values are floats; rotation and weights may also be normalized integers.
            float_only = path in {"translation", "scale"} or not output.get("normalized")
            if (
                interpolation not in {"LINEAR", "STEP", "CUBICSPLINE"}
                or output["type"] != {"translation": "VEC3", "rotation": "VEC4", "scale": "VEC3"}.get(path, "SCALAR")
                or (output["componentType"] != 5126 and float_only)
                or output["count"] != accessors[input_index]["count"] * values_per_key
            ):
                _fail("invalid_animation", "visual.model")
            if path == "rotation":
                component = output["componentType"]
                code, divisor = {5120: ("b", 127), 5121: ("B", 255), 5122: ("h", 32767),
                                 5123: ("H", 65535), 5126: ("f", 1)}[component]
                values = _loaded_values(output, views, bin_chunk, code, 4, sparse_indices[output_index])
                step = 3 if interpolation == "CUBICSPLINE" else 1
                for key in range(1 if step == 3 else 0, output["count"], step):
                    quaternion = (
                        max(-1.0, value / divisor) if component != 5126 else value
                        for value in values[4 * key : 4 * key + 4]
                    )
                    if abs(sum(value * value for value in quaternion) - 1) > 1e-3:
                        _fail("invalid_animation", "visual.model")
            time_accessor = accessors[input_index]
            if not isinstance(time_accessor.get("min"), list) or not isinstance(time_accessor.get("max"), list):
                _fail("invalid_animation", "visual.model")
            if input_index not in scalar_ranges:  # keyframe times live in the binary chunk, not sparse
                _fail("invalid_animation", "visual.model")
            first, last = scalar_ranges[input_index]
            if min(first, time_accessor["min"][0]) < 0 or max(last, time_accessor["max"][0]) > 20:
                _fail("animation_too_long", "visual.model")
    vertex_views = {accessors[index]["bufferView"] for index in vertex_accessors if "bufferView" in accessors[index]}
    nonvertex_views.update(
        accessor["bufferView"] for index, accessor in enumerate(accessors)
        if "bufferView" in accessor and (index not in vertex_accessors or index in nonvertex_accessors)
    )
    if any("byteStride" in view and (index not in vertex_views or index in nonvertex_views)
           for index, view in enumerate(views)):
        _fail("invalid_buffer_view", "visual.model")
    names: set[str] = set()
    skinned_nodes = 0
    parented: set[int] = set()
    for node in nodes:
        if not isinstance(node, dict) or set(node) - {
            "name",
            "mesh",
            "skin",
            "matrix",
            "translation",
            "rotation",
            "scale",
            "children",
            "weights",
            "camera",
            "extensions",
            "extras",
        }:
            _fail("invalid_node", "visual.model")
        if "camera" in node:
            _fail("invalid_node", "visual.model")
        if "mesh" in node and (type(node["mesh"]) is not int or not 0 <= node["mesh"] < len(meshes)):
            _fail("invalid_node", "visual.model")
        if "skin" in node:
            if (
                "mesh" not in node
                or type(node["skin"]) is not int
                or not 0 <= node["skin"] < len(skins)
            ):
                _fail("invalid_node", "visual.model")
            # Every primitive bends with the skin: it has bone influences, and its joint indices name the skin's joints.
            for primitive in meshes[node["mesh"]]["primitives"]:
                joints = primitive["attributes"].get("JOINTS_0")
                if (
                    joints not in uint_highest
                    or accessors[joints]["type"] != "VEC4"
                    or uint_highest[joints] >= len(skins[node["skin"]]["joints"])
                ):
                    _fail("invalid_mesh", "visual.model")
            skinned_nodes += 1
        if "matrix" in node and any(key in node for key in ("translation", "rotation", "scale")):
            _fail("invalid_node", "visual.model")
        for key, size, default in (
            ("matrix", 16, None),
            ("translation", 3, (0, 0, 0)),
            ("rotation", 4, (0, 0, 0, 1)),
            ("scale", 3, (1, 1, 1)),
        ):
            values = node.get(key, default)
            if values is None:
                continue
            if not isinstance(values, (list, tuple)) or len(values) != size:
                _fail("invalid_node", "visual.model")
            for value in values:
                _finite(value, f"visual.model.nodes.{key}", -1e30, 1e30)
            if key == "rotation" and abs(sum(value * value for value in values) - 1) > 1e-3:
                _fail("invalid_node", "visual.model")
        name = node.get("name")
        if name is not None:
            if not isinstance(name, str) or name in names:
                _fail("duplicate_node_name", "visual.model")
            names.add(name)
        children = node.get("children", [])
        if not isinstance(children, list):
            _fail("invalid_node", "visual.model")
        for child in children:  # nodes form trees: one parent each
            if type(child) is not int or child < 0 or child >= len(nodes) or child in parented:
                _fail("invalid_node", "visual.model")
            parented.add(child)
    # Every node that names a mesh draws it again, so the budget counts drawn copies.
    if sum(mesh_triangles[node["mesh"]] for node in nodes if "mesh" in node) > 50_000:
        _fail("too_many_triangles", "visual.model")
    edges = [node.get("children", []) for node in nodes]
    visiting: set[int] = set()
    visited: set[int] = set()

    def visit(index: int) -> None:
        if index in visiting:
            _fail("cyclic_nodes", "visual.model")
        if index in visited:
            return
        visiting.add(index)
        for child in edges[index]:
            visit(child)
        visiting.remove(index)
        visited.add(index)

    for index in range(len(nodes)):
        visit(index)
    root_nodes = scenes[0].get("nodes", [])
    if (
        not isinstance(root_nodes, list)
        or any(type(n) is not int or not 0 <= n < len(nodes) or n in parented for n in root_nodes)
        or len(set(root_nodes)) != len(root_nodes)
    ):
        _fail("invalid_scene", "visual.model")  # scene roots are listed once and have no parent
    reachable: set[int] = set()

    def mark(index: int) -> None:
        if index in reachable:
            return
        reachable.add(index)
        for child in edges[index]:
            mark(child)

    for node in root_nodes:
        mark(node)
    if len(reachable) != len(nodes):
        _fail("unreachable_node", "visual.model")
    used_skins = {
        skins[node["skin"]]["name"] for node in nodes if isinstance(node, dict) and "skin" in node
    }

    # No external buffer/image URIs and no non-finite numbers anywhere.
    def finite_tree(value: Any) -> None:
        if isinstance(value, float) and not math.isfinite(value):
            _fail("invalid_number", "visual.model")
        if isinstance(value, dict):
            for child in value.values():
                finite_tree(child)
        elif isinstance(value, list):
            for child in value:
                finite_tree(child)

    finite_tree(gltf)
    return {
        "nodes": names,
        "clips": clip_names,
        "skins": skin_contracts,
        "skinnedNodes": skinned_nodes,
        "usedSkins": used_skins,
    }


_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def _texture_references(value: Any) -> Any:
    """Every texture reference in materials, extensions included: glTF names them *Texture."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.endswith("Texture"):
                yield item
            yield from _texture_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texture_references(item)


def _png_raw_size(width: int, height: int, depth: int, color: int, interlace: int) -> int:
    """Bytes of filtered scanlines the header promises; 0 for a header no decoder accepts."""
    if color not in _PNG_CHANNELS or depth not in (1, 2, 4, 8, 16) or interlace not in (0, 1):
        return 0
    bits = depth * _PNG_CHANNELS[color]

    def rows(w: int, h: int) -> int:
        return h * (1 + (w * bits + 7) // 8) if w and h else 0

    if not interlace:
        return rows(width, height)
    return sum(rows((width - x + dx - 1) // dx, (height - y + dy - 1) // dy) for x, y, dx, dy in _ADAM7)


def _png_data_inflates(stream: bytes, expected: int) -> bool:
    """The image data is one whole zlib stream holding exactly the scanlines the header promises."""
    inflater = zlib.decompressobj()
    total = 0
    try:
        piece = inflater.decompress(stream, 65536)
        while piece:
            total += len(piece)
            if total > expected:  # also the decompression bomb guard
                return False
            piece = inflater.decompress(inflater.unconsumed_tail, 65536)
    except zlib.error:
        return False
    return expected > 0 and total == expected and inflater.eof


def _check_png_chunks(data: bytes) -> None:
    """Every chunk is whole with a matching CRC, image data is present, and IEND is reached.

    Bytes after IEND are allowed: GLB buffer views pad embedded textures to four bytes.
    """
    cursor = 8
    image_data = bytearray()
    while cursor + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, cursor)
        end = cursor + 12 + length
        if end > len(data):
            _fail("invalid_poster", "poster")
        if zlib.crc32(data[cursor + 4 : end - 4]) != struct.unpack_from(">I", data, end - 4)[0]:
            _fail("invalid_poster", "poster")
        if kind == b"IDAT":
            image_data += data[cursor + 8 : end - 4]
        if kind == b"IEND":
            width, height, depth, color, _, _, interlace = struct.unpack_from(">IIBBBBB", data, 16)
            if not _png_data_inflates(bytes(image_data), _png_raw_size(width, height, depth, color, interlace)):
                _fail("invalid_poster", "poster")
            return
        cursor = end
    _fail("invalid_poster", "poster")


def validate_poster(
    data: bytes, filename: str, max_side: int = 512, max_bytes: int | None = MAX_POSTER_BYTES
) -> str:
    """Check poster signature and dimensions before a client allocates a bitmap."""
    if max_bytes is not None and len(data) > max_bytes:
        _fail("file_too_large", "poster")
    if filename.lower().endswith(".png"):
        if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            _fail("invalid_poster", "poster")
        width, height = struct.unpack_from(">II", data, 16)
        if not (1 <= width <= max_side and 1 <= height <= max_side):
            _fail("poster_dimensions", "poster")
        _check_png_chunks(data)
        mime = "image/png"
    else:
        if len(data) < 4 or data[:2] != b"\xff\xd8":
            _fail("invalid_poster", "poster")
        width = height = scan = 0
        cursor = 2
        # Walk the segments one by one, so a marker's bytes inside metadata are never taken for a marker.
        while cursor + 4 <= len(data) and data[cursor] == 0xFF:
            marker = data[cursor + 1]
            if marker == 0xFF:  # fill byte before a marker
                cursor += 1
                continue
            if marker == 0xDA:
                scan = cursor
                break
            cursor += 2
            if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # standalone markers carry no length
                continue
            if marker in {0xD8, 0xD9}:
                break
            length = int.from_bytes(data[cursor : cursor + 2], "big")
            if length < 2 or cursor + length > len(data):
                break
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                if length < 7:
                    break
                height, width = struct.unpack_from(">HH", data, cursor + 3)
            cursor += length
        # Dimensions alone are not a picture: a scan with coded bytes must follow and the end marker must close
        # it (GLB buffer views may pad with zeros after it).
        scan_header = int.from_bytes(data[scan + 2 : scan + 4], "big") if scan else 0
        coded = scan + 2 + scan_header
        # A scan opens with coded data, never a marker (restart markers come only after coded blocks).
        opens_coded = coded < len(data) and (data[coded] != 0xFF or data[coded + 1 : coded + 2] == b"\x00")
        # Coded data stuffs every 0xFF it holds, so the next marker after it is real; segments after a scan (more
        # scans, tables, metadata) are skipped by length, so an end marker's bytes inside them are never the end.
        end = -1
        cursor = coded
        while scan_header >= 8 and opens_coded:  # 8: length, count and one selector
            cursor = data.find(b"\xff", cursor)
            if cursor < 0 or cursor + 1 >= len(data):
                break
            marker = data[cursor + 1]
            if marker in {0x00, 0xFF} or 0xD0 <= marker <= 0xD7:  # stuffed byte, fill byte, restart marker
                cursor += 1
                continue
            if marker == 0xD9:
                end = cursor
                break
            length = int.from_bytes(data[cursor + 2 : cursor + 4], "big")
            if length < 2 or cursor + 2 + length > len(data):
                break
            cursor += 2 + length
        if not width or not height or end <= coded or not opens_coded or data[end + 2 :].strip(b"\x00"):
            _fail("invalid_poster", "poster")
        mime = "image/jpeg"
    if not (1 <= width <= max_side and 1 <= height <= max_side):
        _fail("poster_dimensions", "poster")
    return mime


def _root() -> Path:
    return get_config_directory() / "mascots"


def _safe_read(path: Path, root: Path, limit: int) -> bytes:
    """Read one regular descendant without following symlinks/reparse points."""
    try:
        rel = path.relative_to(root)
    except ValueError:
        _fail("invalid_asset_path", "asset")
    if not rel.parts:
        _fail("invalid_asset_path", "asset")
    root_info = root.lstat()
    if not stat.S_ISDIR(root_info.st_mode) or _is_reparse(root_info):
        _fail("unsafe_path", "asset")
    if os.open not in getattr(os, "supports_dir_fd", set()):
        current = root
        for component in rel.parts[:-1]:
            current = current / component
            try:
                info = current.lstat()
            except FileNotFoundError:
                _fail("missing_asset", "asset")
            except OSError:
                _fail("unsafe_path", "asset")
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                _fail("unsafe_path", "asset")
        target = current / rel.parts[-1]
        try:
            try:
                before = target.lstat()
            except FileNotFoundError:
                _fail("missing_asset", "asset")
            if not stat.S_ISREG(before.st_mode) or _is_reparse(before) or before.st_size > limit:
                _fail("unsafe_file", "asset")
            with target.open("rb") as handle:
                after = os.fstat(handle.fileno())
                if (
                    not stat.S_ISREG(after.st_mode)
                    or _is_reparse(after)
                    or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
                ):
                    _fail("unsafe_file", "asset")
                data = handle.read(limit + 1)
            if len(data) > limit:
                _fail("file_too_large", "asset")
            return data
        except OSError:
            _fail("unsafe_path", "asset")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    current_fd = os.open(root, flags | getattr(os, "O_DIRECTORY", 0) | nofollow)
    try:
        for component in rel.parts[:-1]:
            try:
                directory_flags = flags | getattr(os, "O_DIRECTORY", 0) | nofollow
                current_fd_next = os.open(component, directory_flags, dir_fd=current_fd)
            except FileNotFoundError:
                _fail("missing_asset", "asset")
            os.close(current_fd)
            current_fd = current_fd_next
            info = os.fstat(current_fd)
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                _fail("unsafe_path", "asset")
        try:
            # O_NONBLOCK: a FIFO named like a manifest opens at once and fails the regular-file check below.
            fd = os.open(rel.parts[-1], flags | nofollow | getattr(os, "O_NONBLOCK", 0), dir_fd=current_fd)
        except FileNotFoundError:
            _fail("missing_asset", "asset")
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or _is_reparse(info) or info.st_size > limit:
                _fail("unsafe_file", "asset")
            chunks: list[bytes] = []
            remaining = limit + 1
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            data = b"".join(chunks)
            if len(data) > limit:
                _fail("file_too_large", "asset")
            return data
        finally:
            os.close(fd)
    except OSError, NotImplementedError:
        _fail("unsafe_path", "asset")
    finally:
        os.close(current_fd)


def _is_reparse(info: os.stat_result) -> bool:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(getattr(info, "st_file_attributes", 0) & reparse)


def build_catalog(root: Path | None = None) -> MascotCatalog:
    root = root or _root()
    errors: list[dict[str, str]] = []
    candidates: list[tuple[str, Path, str, Path]] = []
    try:
        root_info = root.lstat()
        if stat.S_ISLNK(root_info.st_mode) or _is_reparse(root_info) or not stat.S_ISDIR(root_info.st_mode):
            return _snapshot([], [{"file": "mascots", "code": "unsafe_path", "field": "root"}], [], {}, {})
    except FileNotFoundError:
        pass
    except OSError:
        return _snapshot([], [{"file": "mascots", "code": "unreadable_directory", "field": "root"}], [], {}, {})
    for dirname, directory, source, containment_root in _catalog_directories(root):
        try:
            _safe_read_marker_dir(directory, containment_root)
        except MascotValidationError as exc:
            errors.append({"file": dirname, "code": exc.code, "field": exc.field})
            continue
        if not directory.exists():
            continue
        try:
            names = sorted(_list_marker_dir(directory, containment_root))
        except MascotValidationError as exc:
            errors.append({"file": dirname, "code": exc.code, "field": exc.field})
            continue
        except OSError:
            errors.append({"file": dirname, "code": "unreadable_directory", "field": dirname})
            continue
        for filename in names:
            if not filename.lower().endswith(".json"):
                continue
            candidates.append((dirname, directory / filename, source, containment_root))
    if len(candidates) > MAX_ENTRIES:
        errors.append({"file": "mascots", "code": "too_many_entries", "field": "catalog"})
        candidates = candidates[:MAX_ENTRIES]
    items: list[dict[str, Any]] = []
    assets: dict[tuple[str, str, str], tuple[bytes, str]] = {}
    contracts: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    total_asset_bytes = 0
    revision_parts: list[bytes] = []
    for dirname, manifest_path, source, containment_root in candidates:
        filename = manifest_path.name
        try:
            manifest_bytes = _safe_read(manifest_path, containment_root, MAX_MANIFEST_BYTES)
            raw = _parse_json(manifest_bytes, "manifest")
            item_id = raw.get("id") if isinstance(raw, dict) else ""
            if isinstance(item_id, str) and item_id in seen:
                _fail("duplicate_id", "id")

            def asset_read(item: str, name: str, limit: int) -> bytes:
                if not _ID.fullmatch(item) or not _SAFE_ASSET.fullmatch(name) or Path(name).name != name:
                    _fail("invalid_asset_path", "asset")
                if source == "local":
                    return _safe_read(root / "assets" / item / name, root, limit)
                return _safe_read(containment_root / "assets" / item / name, containment_root, limit)

            normalized, item_assets, model_info = _validate_manifest(
                raw, f"{dirname}/{filename}", asset_read, allow_reserved_ids=source == "bundled"
            )
            item_bytes = sum(len(data) for data, _ in item_assets.values())
            if total_asset_bytes + item_bytes > MAX_CATALOG_ASSET_BYTES:
                _fail("catalog_asset_budget", "assets")
            total_asset_bytes += item_bytes
            if isinstance(item_id, str):
                seen.add(item_id)
                contracts[item_id] = model_info
            digest_payload = bytearray(manifest_bytes)
            for role, (data, mime) in sorted(item_assets.items()):
                digest_payload.extend(role.encode() + b"\x00" + data)
            item_revision = hashlib.sha256(digest_payload).hexdigest()
            item = {**normalized, "source": source, "revision": item_revision}
            role_urls = {role: f"/agents/mascots/{item_id}/{item_revision}/{role}" for role in item_assets}
            if role_urls:
                item["assets"] = role_urls
            items.append(item)
            for role, payload in item_assets.items():
                assets[(item_id, item_revision, role)] = payload
            # The whole published item counts, its source included, so moving it between libraries is a change.
            revision_parts.append(json.dumps(item, sort_keys=True).encode())
        except MascotValidationError as exc:
            # Diagnostics contain only the safe basename/ID, never an absolute path.
            safe_name = filename[:128]
            errors.append({"file": safe_name, "code": exc.code, "field": exc.field[:128]})
        except OSError:
            errors.append({"file": filename[:128], "code": "unreadable_file", "field": "manifest"})
        except (
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            OverflowError,
            RecursionError,
            struct.error,
        ):
            errors.append({"file": filename[:128], "code": "invalid_manifest", "field": "schema"})
    items.sort(key=lambda item: item["id"])
    return _snapshot(items, errors, revision_parts, assets, contracts)


def _snapshot(
    items: list[dict[str, Any]],
    errors: list[dict[str, str]],
    revision_parts: list[bytes],
    assets: dict[tuple[str, str, str], tuple[bytes, str]],
    contracts: dict[str, dict[str, Any]],
) -> MascotCatalog:
    """Publish a catalog whose diagnostics always encode and always count toward its revision."""
    # A file name or a quoted key can hold a lone surrogate; "?" stands in so the response encodes.
    clean = tuple(
        {key: value.encode("utf-8", "replace").decode("utf-8") for key, value in error.items()}
        for error in errors  # bounded: one per candidate (at most MAX_ENTRIES), one per folder, one cap notice
    )
    parts = [*revision_parts, *(json.dumps(error, sort_keys=True).encode() for error in clean)]
    return MascotCatalog(hashlib.sha256(b"\n".join(parts)).hexdigest(), tuple(items), clean, assets, contracts)


def _safe_read_marker_dir(directory: Path, root: Path) -> None:
    try:
        info = directory.lstat()
    except FileNotFoundError:
        return
    except OSError:
        _fail("unreadable_directory", "directory")
    if not stat.S_ISDIR(info.st_mode) or _is_reparse(info) or root not in directory.parents:
        _fail("unsafe_path", "directory")


def _list_marker_dir(directory: Path, root: Path) -> list[str]:
    """List a catalog folder through descriptors that refuse links, so a swap after the check lists nothing."""
    if os.listdir not in os.supports_fd or os.open not in os.supports_dir_fd:
        return os.listdir(directory)  # ponytail: Windows lists by path; its reparse check above is the guard
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(root, flags)
    try:
        for component in directory.relative_to(root).parts:
            try:
                next_fd = os.open(component, flags, dir_fd=fd)
            except OSError:
                _fail("unsafe_path", "directory")
            os.close(fd)
            fd = next_fd
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            _fail("unsafe_path", "directory")
        return os.listdir(fd)
    finally:
        os.close(fd)


def _catalog_directories(root: Path) -> list[tuple[str, Path, str, Path]]:
    """Find installed manifests plus optional package-owned bundle manifests."""
    result = [(name, root / name, "local", root) for name in ("parts", "characters")]
    bundled_roots: list[Path] = []
    try:
        from kollabor_config import config_utils

        bundled = config_utils._get_bundled_dir("mascots")
    except (ImportError, AttributeError):
        bundled = None
    # Bundled roots are scanned at the path given, never through a link at the root itself; real paths only dedupe.
    seen: set[str] = set()
    if bundled is not None:
        bundled_roots.append(Path(bundled))
        seen.add(os.path.realpath(bundled))
    try:
        from importlib.resources import files

        resource = files("kollabor_engine").joinpath("mascots", "bundled")
        if resource.is_dir():
            resource_root = Path(str(resource))
            if os.path.realpath(resource_root) not in seen:
                bundled_roots.append(resource_root)
    except (ImportError, ModuleNotFoundError, TypeError, OSError):
        pass
    for bundled_root in bundled_roots:
        result.extend(
            (name, bundled_root / name, "bundled", bundled_root)
            for name in ("parts", "characters")
        )
    return result


def _cache_key(root: Path) -> str:
    # Not resolved: a root that is a link must not share the snapshot of the folder it points to.
    return os.path.abspath(root.expanduser())


def refresh_catalog() -> MascotCatalog:
    """Build and atomically publish a complete snapshot for the active config root."""
    root = _root()
    key = _cache_key(root)
    with _CATALOG_LOCK:
        snapshot = build_catalog(root)
        _CATALOGS[key] = snapshot
        _CATALOGS.move_to_end(key)
        while len(_CATALOGS) > _MAX_CACHED_ROOTS:
            _CATALOGS.popitem(last=False)
        return snapshot


def get_catalog() -> MascotCatalog:
    key = _cache_key(_root())
    with _CATALOG_LOCK:
        snapshot = _CATALOGS.get(key)
        if snapshot is not None:
            _CATALOGS.move_to_end(key)
            return snapshot
        snapshot = build_catalog(_root())
        _CATALOGS[key] = snapshot
        _CATALOGS.move_to_end(key)
        while len(_CATALOGS) > _MAX_CACHED_ROOTS:
            _CATALOGS.popitem(last=False)
        return snapshot


def read_asset(item_id: str, revision: str, role: str) -> tuple[bytes, str]:
    with _CATALOG_LOCK:
        catalog = _CATALOGS.get(_cache_key(_root()))
        if catalog is None:
            _CATALOGS.clear()  # the root changed: a return to the old one must rebuild, never serve its old snapshot
        valid = _ID.fullmatch(item_id) and re.fullmatch(r"[a-f0-9]{64}", revision) and role in {"model", "poster"}
        if catalog is None or not valid:
            raise KeyError((item_id, revision, role))
        try:
            return catalog.assets[(item_id, revision, role)]
        except KeyError:
            raise KeyError((item_id, revision, role)) from None


def compatible_skin(part: dict[str, Any], character: dict[str, Any], skin_name: str) -> bool:
    """Require equal named joints, rest transforms and inverse bind matrices."""
    part_skins = part.get("skins", {})
    character_skins = character.get("skins", {})
    if len(part_skins) != 1 or skin_name not in character_skins:
        return False
    left = next(iter(part_skins.values()))
    right = character_skins[skin_name]
    if left["joints"] != right["joints"]:
        return False

    def scalars(value: Any):
        if isinstance(value, (list, tuple)):
            for child in value:
                yield from scalars(child)
        else:
            yield float(value)

    for joint in left["joints"]:
        for category in ("rest", "inverseBind"):
            first, second = left[category][joint], right[category][joint]
            first_values, second_values = tuple(scalars(first)), tuple(scalars(second))
            if len(first_values) != len(second_values) or any(
                not math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5)
                for a, b in zip(first_values, second_values, strict=True)
            ):
                return False
    return True
