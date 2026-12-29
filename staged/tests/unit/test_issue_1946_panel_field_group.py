"""Optional panel field groups preserve old wire shapes (#1946)."""

from kollabor.panels.base import make_field


def test_make_field_omits_group_when_unspecified():
    field = make_field("name", "text_input", "Name")

    assert "group" not in field


def test_make_field_includes_named_group():
    field = make_field("name", "text_input", "Name", group="Identity")

    assert field["group"] == "Identity"
