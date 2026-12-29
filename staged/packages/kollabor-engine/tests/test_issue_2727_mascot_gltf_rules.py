"""Regression coverage for mascot glTF rotation and buffer view stride rules."""

import json
import struct
from pathlib import Path

import pytest
from kollabor_engine.mascots import catalog

BODY = Path(__file__).resolve().parents[3] / "bundles/mascots/examples/clay-walker/body.glb"


def edited(edit):
    data = BODY.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + length])
    edit(document)
    chunk = json.dumps(document, separators=(",", ":")).encode()
    chunk += b" " * (-len(chunk) % 4)
    rest = data[20 + length :]
    return struct.pack("<4sIII4s", b"glTF", 2, 20 + len(chunk) + len(rest), len(chunk), b"JSON") + chunk + rest


def rotation(document):
    animation = document["animations"][0]
    channel = next(c for c in animation["channels"] if c["target"]["path"] == "rotation")
    return document["accessors"][animation["samplers"][channel["sampler"]]["output"]]


def test_bundled_model_is_accepted():
    catalog.validate_glb(edited(lambda _: None))


def test_zero_rotation_keyframes_are_refused():
    def zero(document):
        accessor = rotation(document)
        accessor.pop("bufferView")
        accessor.pop("byteOffset", None)

    with pytest.raises(catalog.MascotValidationError, match="invalid_animation"):
        catalog.validate_glb(edited(zero))


@pytest.mark.parametrize("stride", [0, 2, 6, 253, 256, True])
def test_invalid_stride_is_refused(stride):
    def add_view(document):
        document["bufferViews"].append({"buffer": 0, "byteLength": 0, "byteStride": stride})

    with pytest.raises(catalog.MascotValidationError, match="invalid_buffer_view"):
        catalog.validate_glb(edited(add_view))


def test_stride_on_animation_view_is_refused():
    def stride_animation(document):
        accessor = rotation(document)
        document["bufferViews"][accessor["bufferView"]]["byteStride"] = 16

    with pytest.raises(catalog.MascotValidationError, match="invalid_buffer_view"):
        catalog.validate_glb(edited(stride_animation))


def test_stride_on_unreferenced_view_is_refused():
    def stride_unreferenced(document):
        document["bufferViews"].append({"buffer": 0, "byteLength": 0, "byteStride": 16})

    with pytest.raises(catalog.MascotValidationError, match="invalid_buffer_view"):
        catalog.validate_glb(edited(stride_unreferenced))
