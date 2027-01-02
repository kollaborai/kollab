"""Dropdown settings distinguish JSON booleans from numbers."""

import json

import pytest

from kollabor.panels.config import validate_config_changes
from kollabor_plugins.settings import save


@pytest.mark.parametrize(
    ("options", "value", "accepted"),
    [
        ([1], True, False),
        ([0], False, False),
        ([True], 1, False),
        ([False], 0, False),
        ([1], 1, True),
        ([1], 1.0, True),
        ([True], True, True),
        ([1, True], True, True),
        ([], True, False),
        (["選択"], "選択", True),
    ],
)
def test_panel_dropdown_validation(options, value, accepted):
    fields = {"choice": {"type": "dropdown", "editable": True, "options": options}}
    errors = validate_config_changes(fields, {"choice": value})
    assert errors == ({} if accepted else {"choice": "not one of the options"})


def test_installed_plugin_dropdown_rejects_boolean_without_writing(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / ".kollab"
    package = home / "plugins" / "example"
    package.mkdir(parents=True)
    (home / "plugins.json").write_text(json.dumps({"plugins": {"example": {}}, "dev": {}}))
    (package / "kollab-plugin.json").write_text(json.dumps({"settings": "settings.json"}))
    (package / "settings.json").write_text(json.dumps({"widgets": [
        {"type": "dropdown", "config_path": "choice", "options": [1]},
    ]}))
    save("example", {"choice": 1})
    values = home / "plugin-data" / "example" / "values.json"
    with pytest.raises(ValueError, match="Invalid value"):
        save("example", {"choice": True})
    assert json.loads(values.read_text()) == {"choice": 1}
