"""#2762: mascot authors get the GLB rules enforced by the installer."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "bundles/skills/mascot-creation/SKILL.md"


def test_skill_explains_the_only_allowed_gltf_extension_and_threejs_emissive_rule():
    text = SKILL.read_text()
    assert "The only allowed glTF extension is `KHR_materials_unlit`" in text
    assert "Three.js exports `KHR_materials_emissive_strength`" in text
    assert "`emissiveIntensity` is not 1" in text


def test_skill_requires_unique_names_for_all_named_nodes():
    text = SKILL.read_text()
    assert "Give every named node a unique name" in text
    assert "naming two meshes `Eye` will fail" in text
