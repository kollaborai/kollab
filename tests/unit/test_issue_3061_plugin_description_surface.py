"""Plugins say what they do and where they work: description and surface (#3061)."""

import json

import pytest

SURFACES = {"both", "terminal", "web"}


def _package(root, **extra):
    root.mkdir(parents=True)
    manifest = {
        "format": 1,
        "id": "hello",
        "name": "Hello",
        "version": "1.0",
        "description": "Says hello in chat",
        "kollab": ">=0.1",
        **extra,
    }
    (root / "kollab-plugin.json").write_text(json.dumps(manifest))
    return root


def test_manifest_accepts_each_surface(tmp_path):
    from kollabor_plugins.packages import validate_manifest

    for surface in SURFACES:
        root = _package(tmp_path / surface, surface=surface)
        assert validate_manifest(root, "1.0.0")["surface"] == surface


@pytest.mark.parametrize("bad", ["tui", "", "Both", 1, ["web"], None])
def test_manifest_refuses_a_bad_surface(tmp_path, bad):
    from kollabor_plugins.packages import validate_manifest

    root = _package(tmp_path / "bad", surface=bad)
    with pytest.raises(ValueError, match="surface"):
        validate_manifest(root, "1.0.0")


def test_installed_entry_carries_description_and_surface(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_plugins.packages import files_sha256
    from kollabor_plugins.registry import plugin_entries

    builtin = tmp_path / "builtin"
    builtin.mkdir()
    home = tmp_path / ".kollab"
    root = _package(home / "plugins" / "hello", surface="terminal")
    record = {"enabled": True, "source": "https://example.invalid/r", "commit": "a" * 40,
              "files_sha256": files_sha256(root), "granted": []}
    (home / "plugins.json").write_text(json.dumps({"plugins": {"hello": record}, "dev": {}}))
    entry = next(item for item in plugin_entries(builtin) if item["id"] == "hello")
    assert entry["description"] == "Says hello in chat"
    assert entry["surface"] == "terminal"


def test_entry_without_a_surface_reports_none(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_plugins.packages import files_sha256
    from kollabor_plugins.registry import plugin_entries

    builtin = tmp_path / "builtin"
    builtin.mkdir()
    home = tmp_path / ".kollab"
    root = _package(home / "plugins" / "hello")
    record = {"enabled": True, "source": "https://example.invalid/r", "commit": "a" * 40,
              "files_sha256": files_sha256(root), "granted": []}
    (home / "plugins.json").write_text(json.dumps({"plugins": {"hello": record}, "dev": {}}))
    entry = next(item for item in plugin_entries(builtin) if item["id"] == "hello")
    assert entry["surface"] is None


def test_inventory_drops_an_unknown_surface_and_an_oversized_description():
    from kollabor_plugins.registry import _normalize_plugin_entry

    entry = _normalize_plugin_entry(
        {"id": "hello", "kind": "installed", "surface": "tui", "description": "x" * 5000}
    )
    assert entry["surface"] is None
    assert entry["description"] is None


def test_inventory_ignores_unhashable_surface():
    from kollabor_plugins.registry import _normalize_plugin_entry

    entry = _normalize_plugin_entry(
        {"id": "hello", "kind": "built-in", "surface": ["web"], "description": "Hello"}
    )
    assert entry is not None
    assert entry["surface"] is None


def test_every_builtin_plugin_has_a_description_and_surface(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    from kollabor_plugins.registry import plugin_entries

    entries = [entry for entry in plugin_entries() if entry["kind"] == "built-in"]
    assert entries, "no built-in plugins were discovered"
    missing = [e["id"] for e in entries if not (e.get("description") or "").strip()]
    assert not missing, f"built-in plugins with no description: {missing}"
    bad = [e["id"] for e in entries if e.get("surface") not in SURFACES]
    assert not bad, f"built-in plugins with no valid surface: {bad}"
    long = [e["id"] for e in entries if len(e["description"]) > 110]
    assert not long, f"descriptions over 110 characters: {long}"
