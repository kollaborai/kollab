"""Issue 1673 coverage for bundled-plugin lifecycle and packaged assets."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from kollabor_webui.server import create_app
from packaging.version import Version

from kollabor.version import get_runtime_version
from kollabor_plugins import registry as plugin_registry
from kollabor_plugins.packages import validate_manifest
from kollabor_plugins.settings import set_enabled
from scripts import build_binary


class _EmptyPluginRegistry:
    """Keep this test focused on package manifests, not Python plugins."""

    discovery = SimpleNamespace(plugin_configs={}, plugin_classes={})
    package_errors: dict[str, str] = {}

    def __init__(self, *args, **kwargs):
        pass

    def discover_classes_only(self):
        return []

    def get_merged_config(self):
        return {}


def _manifest(plugin_id: str = "git", *, builtin: bool = True, panels=None) -> dict:
    return {
        "format": 1,
        "id": plugin_id,
        "name": "Git",
        "version": "0.1.0",
        "description": "The Git editor panel.",
        "kollab": f">={Version(get_runtime_version()).public}",
        "builtin": builtin,
        "web": {"entry": "web/dist/index.js", "style": "web/dist/index.css"},
        "contributes": {"editorPanels": panels if panels is not None else [{"id": "git", "label": "Git"}]},
    }


def _write_bundle(bundle_dir: Path, plugin_id: str = "git", *, builtin: bool = True) -> Path:
    root = bundle_dir / plugin_id
    dist = root / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.js").write_text("export default function setup() {}\n", encoding="utf-8")
    (dist / "index.css").write_text(".git-panel {}\n", encoding="utf-8")
    (root / "kollab-plugin.json").write_text(json.dumps(_manifest(plugin_id, builtin=builtin)), encoding="utf-8")
    return root


@pytest.fixture
def plugin_environment(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    bundle_dir = tmp_path / "bundles" / "plugins"
    bundle_dir.mkdir(parents=True)
    loose_plugins = tmp_path / "plugins"
    loose_plugins.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugin_registry, "PluginRegistry", _EmptyPluginRegistry)
    # The implementation searches the installed bundle root; keep this test isolated.
    monkeypatch.setattr(plugin_registry, "_bundled_plugins_dir", lambda: bundle_dir, raising=False)
    return home, bundle_dir, loose_plugins


def _inventory_entry(loose_plugins: Path, plugin_id: str = "git") -> dict:
    return next(item for item in plugin_registry.plugin_entries(loose_plugins) if item["id"] == plugin_id)


def test_editor_panel_manifest_requires_unique_nonempty_ids_and_labels(tmp_path):
    root = _write_bundle(tmp_path / "plugins")
    valid = validate_manifest(root, get_runtime_version())
    assert valid["contributes"]["editorPanels"] == [{"id": "git", "label": "Git"}]

    manifest_path = root / "kollab-plugin.json"
    for panels in (
        [{"id": "git", "label": "Git"}, {"id": "git", "label": "Git again"}],
        [{"id": "git", "label": "   "}],
        [{"id": "bad id", "label": "Git"}],
    ):
        manifest = _manifest(panels=panels)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="editorPanels"):
            validate_manifest(root, get_runtime_version())


def test_builtin_package_defaults_on_and_persists_disable_and_reenable(plugin_environment):
    home, bundle_dir, loose_plugins = plugin_environment
    _write_bundle(bundle_dir)

    entry = _inventory_entry(loose_plugins)
    assert entry["kind"] == "built-in"
    assert entry["enabled"] is True
    assert entry["state"] == "ok"
    assert entry["web"]["entry"].endswith("index.js")
    assert entry["contributes"]["editorPanels"] == [{"id": "git", "label": "Git"}]

    set_enabled("git", False, kind="built-in")
    disabled = _inventory_entry(loose_plugins)
    assert disabled["enabled"] is False
    assert disabled["state"] == "off"
    saved = json.loads((home / ".kollab" / "config.json").read_text(encoding="utf-8"))
    assert saved["plugins"]["git"]["enabled"] is False

    set_enabled("git", True, kind="built-in")
    assert _inventory_entry(loose_plugins)["enabled"] is True


def test_broken_bundle_manifest_does_not_hide_healthy_builtins(plugin_environment):
    _, bundle_dir, loose_plugins = plugin_environment
    _write_bundle(bundle_dir)
    broken = bundle_dir / "broken"
    broken.mkdir()
    (broken / "kollab-plugin.json").write_text("{not json", encoding="utf-8")

    entries = plugin_registry.plugin_entries(loose_plugins)
    assert any(item["id"] == "git" for item in entries)
    assert not any(item["id"] == "broken" for item in entries)


def test_builtin_asset_route_checks_enabled_state_and_real_path(plugin_environment, tmp_path):
    _, bundle_dir, _ = plugin_environment
    root = _write_bundle(bundle_dir)
    client = TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234))
    assert client.get("/plugins/git/web/index.js").status_code == 200
    outside = tmp_path / "outside.js"
    outside.write_text("export default () => 'outside';\n", encoding="utf-8")
    (root / "web" / "dist" / "escape.js").symlink_to(outside)
    assert client.get("/plugins/git/web/escape.js").status_code == 404
    assert client.get("/plugins/git/web/%2e%2e%2foutside.js").status_code == 404

    set_enabled("git", False, kind="built-in")
    assert client.get("/plugins/git/web/index.js").status_code == 404
    set_enabled("git", True, kind="built-in")
    assert client.get("/plugins/git/web/index.js").status_code == 200


def test_binary_builder_accepts_style_only_bundled_web_asset(tmp_path):
    verifier = getattr(build_binary, "verify_bundled_plugin_assets", None)
    assert callable(verifier)

    wheel = tmp_path / "kollab-0.1.0-py3-none-any.whl"
    manifest = _manifest()
    manifest["web"] = {"style": "web/dist/index.css"}
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("bundles/plugins/git/kollab-plugin.json", json.dumps(manifest))
        archive.writestr("bundles/plugins/git/web/dist/index.css", ".git-panel {}\n")
    verifier([wheel])


def test_binary_builder_rejects_missing_bundled_web_assets(tmp_path):
    verifier = getattr(build_binary, "verify_bundled_plugin_assets", None)
    assert callable(verifier), "single-file builds must verify bundled plugin assets in their wheel"

    wheel = tmp_path / "kollab-0.1.0-py3-none-any.whl"
    manifest = _manifest()
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("bundles/plugins/git/kollab-plugin.json", json.dumps(manifest))
        archive.writestr("bundles/plugins/git/web/dist/index.js", "export default function setup() {}\n")
        archive.writestr("bundles/plugins/git/web/dist/index.css", ".git-panel {}\n")
    verifier([wheel])

    broken_wheel = tmp_path / "kollab-broken-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(broken_wheel, "w") as archive:
        archive.writestr("bundles/plugins/git/kollab-plugin.json", json.dumps(manifest))
        archive.writestr("bundles/plugins/git/web/dist/index.css", ".git-panel {}\n")
    with pytest.raises(SystemExit, match="index.js"):
        verifier([broken_wheel])


def test_bundled_capability_plugin_is_off_without_review(plugin_environment):
    home, bundle_dir, loose_plugins = plugin_environment
    root = _write_bundle(bundle_dir, "create-plugin")
    manifest = _manifest("create-plugin")
    manifest["uses"] = ["agents"]
    (root / "kollab-plugin.json").write_text(json.dumps(manifest))
    entry = _inventory_entry(loose_plugins, "create-plugin")
    assert entry["kind"] == "built-in"
    assert entry["enabled"] is False
    assert entry["state"] == "off"
    assert entry["uses"] == ["agents"]
    assert entry["granted"] == []
    with pytest.raises(ValueError, match="review"):
        set_enabled("create-plugin", True, kind="built-in")
    client = TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 1234))
    assert client.get("/plugins/create-plugin/web/index.js").status_code == 404
