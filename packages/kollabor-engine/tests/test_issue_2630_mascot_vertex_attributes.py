"""Issue #2630: a mascot model's vertex attributes follow glTF 2.0, so the web host draws what the catalog takes."""

import json
import struct
from pathlib import Path

import pytest
from kollabor_engine.mascots import catalog as mascot_catalog  # type: ignore[import-not-found]

BODY = Path(__file__).resolve().parents[3] / "bundles" / "mascots" / "examples" / "clay-walker" / "body.glb"


def _edited(edit) -> bytes:
    """The bundled Clay Walker body with only its JSON chunk changed."""
    data = BODY.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + length])
    edit(document)
    chunk = json.dumps(document, separators=(",", ":")).encode()
    chunk += b" " * (-len(chunk) % 4)
    rest = data[20 + length :]
    header = struct.pack("<4sII", b"glTF", 2, 20 + len(chunk) + len(rest))
    return header + struct.pack("<I4s", len(chunk), b"JSON") + chunk + rest


def _skinned_primitive(document: dict) -> dict:
    return next(p for mesh in document["meshes"] for p in mesh["primitives"] if "JOINTS_0" in p["attributes"])


def _refused(edit) -> None:
    with pytest.raises(mascot_catalog.MascotValidationError) as refused:
        mascot_catalog.validate_glb(_edited(edit))
    assert (refused.value.code, refused.value.field) == ("invalid_mesh", "visual.model")


def test_the_bundled_body_is_accepted():
    mascot_catalog.validate_glb(_edited(lambda _document: None))


def test_joint_indices_that_are_not_four_integers_are_refused():
    def joints_are_positions(document):
        primitive = _skinned_primitive(document)
        primitive["attributes"]["JOINTS_0"] = primitive["attributes"]["POSITION"]

    _refused(joints_are_positions)


def test_joint_indices_without_weights_are_refused():
    _refused(lambda document: _skinned_primitive(document)["attributes"].pop("WEIGHTS_0"))


def test_a_vertex_attribute_with_another_vertex_count_is_refused():
    def short_weights(document):
        primitive = _skinned_primitive(document)
        other = next(
            index
            for index, accessor in enumerate(document["accessors"])
            if accessor["type"] == "VEC4"
            and accessor["componentType"] == 5126
            and accessor["count"] != document["accessors"][primitive["attributes"]["POSITION"]]["count"]
        )
        primitive["attributes"]["WEIGHTS_0"] = other

    _refused(short_weights)


def test_a_position_that_is_not_three_floats_is_refused():
    def flat_positions(document):
        primitive = _skinned_primitive(document)
        primitive["attributes"]["POSITION"] = primitive["attributes"]["JOINTS_0"]

    _refused(flat_positions)


def test_normalized_joint_indices_are_refused():
    def normalized_joints(document):
        document["accessors"][_skinned_primitive(document)["attributes"]["JOINTS_0"]]["normalized"] = True

    _refused(normalized_joints)


def test_normalized_floats_are_refused():
    def normalized_positions(document):
        document["accessors"][_skinned_primitive(document)["attributes"]["POSITION"]]["normalized"] = True

    with pytest.raises(mascot_catalog.MascotValidationError):
        mascot_catalog.validate_glb(_edited(normalized_positions))
