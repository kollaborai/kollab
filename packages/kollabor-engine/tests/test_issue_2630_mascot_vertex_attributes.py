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


def _refused(edit, code: str = "invalid_mesh") -> None:
    with pytest.raises(mascot_catalog.MascotValidationError) as refused:
        mascot_catalog.validate_glb(_edited(edit))
    assert (refused.value.code, refused.value.field) == (code, "visual.model")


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


def _skinned_node(document: dict) -> dict:
    return next(node for node in document["nodes"] if "skin" in node)


def test_a_skinned_node_whose_mesh_has_no_bone_influences_is_refused():
    def unweighted(document):
        for primitive in document["meshes"][_skinned_node(document)["mesh"]]["primitives"]:
            primitive["attributes"].pop("JOINTS_0", None)
            primitive["attributes"].pop("WEIGHTS_0", None)

    _refused(unweighted)


def test_a_second_set_of_bone_influences_is_refused():
    # The web host draws four bone influences per vertex, from JOINTS_0 and WEIGHTS_0 only.
    def eight_influences(document):
        attributes = _skinned_primitive(document)["attributes"]
        attributes["JOINTS_1"], attributes["WEIGHTS_1"] = attributes["JOINTS_0"], attributes["WEIGHTS_0"]

    _refused(eight_influences)


def test_joint_indices_past_the_end_of_the_skin_are_refused():
    def one_joint_skin(document):
        skin = document["skins"][_skinned_node(document)["skin"]]
        skin["joints"] = skin["joints"][:1]
        skin.pop("inverseBindMatrices", None)

    _refused(one_joint_skin)


def _vertex_count(document: dict, primitive: dict) -> int:
    return document["accessors"][primitive["attributes"]["POSITION"]]["count"]


def test_triangle_indices_that_are_not_unsigned_integers_are_refused():
    def float_indices(document):
        primitive = _skinned_primitive(document)
        primitive["indices"] = primitive["attributes"]["POSITION"]

    _refused(float_indices)


def test_triangle_indices_past_the_last_vertex_are_refused():
    def borrowed_indices(document):
        primitives = sorted(
            (p for mesh in document["meshes"] for p in mesh["primitives"]),
            key=lambda p: _vertex_count(document, p),
        )
        smallest = primitives[0]
        larger = [p for p in primitives if _vertex_count(document, p) > _vertex_count(document, smallest)]
        # The shortest index list of a larger primitive: it names vertices the smallest one lacks, within the budgets.
        smallest["indices"] = min(larger, key=lambda p: document["accessors"][p["indices"]]["count"])["indices"]

    _refused(borrowed_indices)


def test_a_triangle_list_with_a_partial_triangle_is_refused():
    def partial_triangle(document):
        document["accessors"][_skinned_primitive(document)["indices"]]["count"] -= 1

    _refused(partial_triangle)


def _position(document: dict) -> dict:
    return document["accessors"][_skinned_primitive(document)["attributes"]["POSITION"]]


def test_position_bounds_that_do_not_match_the_vertices_are_refused():
    # three.js sizes a mesh's bounding sphere from these, so stale bounds cull a visible mesh.
    def stale_bounds(document):
        position = _position(document)
        position["min"] = [value + 10000 for value in position["min"]]
        position["max"] = [value + 10000 for value in position["max"]]

    _refused(stale_bounds, "invalid_accessor")


def test_bounds_written_with_fewer_digits_are_accepted():
    def rounded(document):
        for accessor in document["accessors"]:
            for key in ("min", "max"):
                if key in accessor and accessor["componentType"] == 5126:
                    accessor[key] = [round(value, 5) for value in accessor[key]]

    mascot_catalog.validate_glb(_edited(rounded))


def test_an_accessor_off_its_component_boundary_is_refused():
    def shifted(document):
        indices = document["accessors"][_skinned_primitive(document)["indices"]]
        indices["byteOffset"] = indices.get("byteOffset", 0) + 1
        indices["count"] -= 3

    _refused(shifted, "invalid_accessor")


def test_a_node_rotation_that_is_not_a_unit_quaternion_is_refused():
    def doubled(document):
        node = next(node for node in document["nodes"] if "rotation" in node)
        node["rotation"] = [2 * value for value in node["rotation"]]

    _refused(doubled, "invalid_node")


def _morphed(document: dict) -> tuple[dict, dict]:
    mesh = next(mesh for mesh in document["meshes"] if any("targets" in p for p in mesh["primitives"]))
    return mesh, next(p for p in mesh["primitives"] if "targets" in p)


def test_a_morph_target_position_without_bounds_is_refused():
    # three.js grows the mesh bounds by each target's POSITION bounds; without them a morphed mesh can be culled.
    def no_target_bounds(document):
        target = document["accessors"][_morphed(document)[1]["targets"][0]["POSITION"]]
        del target["min"], target["max"]

    _refused(no_target_bounds)


def test_a_morph_target_with_another_vertex_count_is_refused():
    def short_target(document):
        _mesh, primitive = _morphed(document)
        count = document["accessors"][primitive["attributes"]["POSITION"]]["count"]
        primitive["targets"][0]["POSITION"] = next(
            index
            for index, accessor in enumerate(document["accessors"])
            if accessor["type"] == "VEC3" and accessor["componentType"] == 5126 and accessor["count"] != count
        )

    _refused(short_target)


def test_mesh_weights_for_another_number_of_morph_targets_are_refused():
    _refused(lambda document: _morphed(document)[0]["weights"].append(0))


def _sampler(document: dict, path: str) -> tuple[dict, dict, dict]:
    animation = document["animations"][0]
    channel = next(channel for channel in animation["channels"] if channel["target"]["path"] == path)
    return animation, channel, animation["samplers"][channel["sampler"]]


def test_keyframe_values_with_another_count_than_the_times_are_refused():
    def short_values(document):
        document["accessors"][_sampler(document, "rotation")[2]["output"]]["count"] -= 1

    _refused(short_values, "invalid_animation")


def test_keyframe_values_of_the_wrong_type_for_the_path_are_refused():
    def translations_as_rotations(document):
        _animation, _channel, rotation = _sampler(document, "rotation")
        rotation["output"] = _sampler(document, "translation")[2]["output"]

    _refused(translations_as_rotations, "invalid_animation")


def test_morph_weight_keyframes_need_one_value_per_target():
    def one_value_per_time(document):
        _animation, _channel, weights = _sampler(document, "weights")
        weights["output"] = weights["input"]  # one float per keyframe time, for a mesh with two targets

    _refused(one_value_per_time, "invalid_animation")


def test_an_unknown_interpolation_is_refused():
    def quadratic(document):
        _sampler(document, "rotation")[2]["interpolation"] = "QUADRATIC"

    _refused(quadratic, "invalid_animation")


def test_two_channels_driving_the_same_node_property_are_refused():
    def doubled_channel(document):
        animation, channel, _sampler_ = _sampler(document, "rotation")
        animation["channels"].append(dict(channel))

    _refused(doubled_channel, "invalid_animation")


def _binary() -> bytes:
    data = BODY.read_bytes()
    return data[20 + struct.unpack_from("<I", data, 12)[0] + 8 :]


def _view_over(document: dict, accessor_index: int, length: int) -> int:
    """A new strideless buffer view over the start of an accessor's own data, for sparse values."""
    accessor = document["accessors"][accessor_index]
    view = document["bufferViews"][accessor["bufferView"]]
    document["bufferViews"].append(
        {"buffer": 0, "byteOffset": view.get("byteOffset", 0) + accessor.get("byteOffset", 0), "byteLength": length}
    )
    return len(document["bufferViews"]) - 1


def _first_vertex(document: dict, accessor_index: int) -> tuple[float, ...]:
    accessor = document["accessors"][accessor_index]
    view = document["bufferViews"][accessor["bufferView"]]
    return struct.unpack_from("<3f", _binary(), view.get("byteOffset", 0) + accessor.get("byteOffset", 0))


def _override_first_index(document: dict, target: dict, values_from: int, length: int = 12) -> None:
    """Make target a sparse accessor whose first-indexed element takes the first element of accessor values_from."""
    primitive = _skinned_primitive(document)
    indices = document["accessors"][primitive["indices"]]
    target["sparse"] = {
        "count": 1,
        "indices": {
            "bufferView": indices["bufferView"],
            "byteOffset": indices.get("byteOffset", 0),
            "componentType": indices["componentType"],
        },
        "values": {"bufferView": _view_over(document, values_from, length)},
    }


def test_a_sparse_position_is_read_with_its_overrides():
    # glTF allows sparse POSITION data; three.js applies the overrides, so the catalog does too.
    def same_vertex(document):
        index = _skinned_primitive(document)["attributes"]["POSITION"]
        _override_first_index(document, document["accessors"][index], index)

    mascot_catalog.validate_glb(_edited(same_vertex))


def _outside(document: dict, accessor_index: int) -> int:
    """A POSITION accessor whose first vertex lies outside the declared bounds of accessor_index."""
    bounds = document["accessors"][accessor_index]
    return next(
        primitive["attributes"]["POSITION"]
        for mesh in document["meshes"]
        for primitive in mesh["primitives"]
        if any(
            not low - 1e-3 <= value <= high + 1e-3
            for value, low, high in zip(
                _first_vertex(document, primitive["attributes"]["POSITION"]), bounds["min"], bounds["max"]
            )
        )
    )


def test_a_sparse_position_override_outside_the_declared_bounds_is_refused():
    def moved_vertex(document):
        index = _skinned_primitive(document)["attributes"]["POSITION"]
        _override_first_index(document, document["accessors"][index], _outside(document, index))

    _refused(moved_vertex, "invalid_accessor")


def test_a_sparse_morph_target_outside_its_declared_bounds_is_refused():
    def moved_target(document):
        target = _morphed(document)[1]["targets"][0]["POSITION"]
        _override_first_index(document, document["accessors"][target], _outside(document, target))

    _refused(moved_target, "invalid_accessor")


def test_a_skin_may_carry_more_inverse_bind_matrices_than_joints():
    # glTF asks for at least one matrix per joint; three.js reads one per joint.
    def extra_matrix(document):
        skin = document["skins"][_skinned_node(document)["skin"]]
        floats = max(
            (p["attributes"]["POSITION"] for mesh in document["meshes"] for p in mesh["primitives"]),
            key=lambda index: document["accessors"][index]["count"],
        )
        document["accessors"].append(
            {
                "bufferView": _view_over(document, floats, 64 * (len(skin["joints"]) + 1)),
                "componentType": 5126,
                "count": len(skin["joints"]) + 1,
                "type": "MAT4",
            }
        )
        skin["inverseBindMatrices"] = len(document["accessors"]) - 1

    mascot_catalog.validate_glb(_edited(extra_matrix))


def test_color_and_texture_coordinate_morph_targets_are_accepted():
    # glTF 2.0 morph targets may move COLOR_n and TEXCOORD_n as well; three.js loads COLOR_0 morphs.
    def colored_targets(document):
        _mesh, primitive = _morphed(document)
        for target in primitive["targets"]:
            target["COLOR_0"] = target["POSITION"]
            target["TEXCOORD_0"] = primitive["attributes"]["TEXCOORD_0"]

    mascot_catalog.validate_glb(_edited(colored_targets))


def test_sparse_triangle_indices_are_read_with_their_overrides():
    def same_index(document):
        index = _skinned_primitive(document)["indices"]
        _override_first_index(document, document["accessors"][index], index, length=2)

    mascot_catalog.validate_glb(_edited(same_index))


def test_a_sparse_triangle_index_past_the_last_vertex_is_refused():
    def far_index(document):
        primitive = _skinned_primitive(document)
        vertices = _vertex_count(document, primitive)
        source = max(
            (p for mesh in document["meshes"] for p in mesh["primitives"]), key=lambda p: _vertex_count(document, p)
        )["indices"]
        accessor = document["accessors"][source]
        view = document["bufferViews"][accessor["bufferView"]]
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        values = struct.unpack_from(f"<{accessor['count']}H", _binary(), start)
        far = next(order for order, value in enumerate(values) if value >= vertices)
        document["bufferViews"].append({"buffer": 0, "byteOffset": start + 2 * far, "byteLength": 2})
        indices = document["accessors"][primitive["indices"]]
        indices["sparse"] = {
            "count": 1,
            "indices": {
                "bufferView": indices["bufferView"],
                "byteOffset": indices.get("byteOffset", 0),
                "componentType": 5123,
            },
            "values": {"bufferView": len(document["bufferViews"]) - 1},
        }

    _refused(far_index)


def test_sparse_joint_indices_are_read_with_their_overrides():
    def same_joints(document):
        joints = _skinned_primitive(document)["attributes"]["JOINTS_0"]
        accessor = document["accessors"][joints]
        size = {5121: 1, 5123: 2}[accessor["componentType"]] * 4
        _override_first_index(document, accessor, joints, length=size)

    mascot_catalog.validate_glb(_edited(same_joints))


def test_sparse_inverse_bind_matrices_are_read_with_their_overrides():
    def same_matrix(document):
        skin = document["skins"][_skinned_node(document)["skin"]]
        matrices = document["accessors"][skin["inverseBindMatrices"]]
        indices = document["accessors"][_skinned_primitive(document)["indices"]]
        view = document["bufferViews"][indices["bufferView"]]
        start = view.get("byteOffset", 0) + indices.get("byteOffset", 0)
        values = struct.unpack_from(f"<{indices['count']}H", _binary(), start)
        low = next(order for order, value in enumerate(values) if value < matrices["count"])
        document["bufferViews"].append({"buffer": 0, "byteOffset": start + 2 * low, "byteLength": 2})
        matrices["sparse"] = {
            "count": 1,
            "indices": {"bufferView": len(document["bufferViews"]) - 1, "componentType": 5123},
            "values": {"bufferView": _view_over(document, skin["inverseBindMatrices"], 64)},
        }

    mascot_catalog.validate_glb(_edited(same_matrix))
