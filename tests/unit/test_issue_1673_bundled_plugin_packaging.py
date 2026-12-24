"""Issue 1673 regression coverage for bundled plugin collisions and packaging."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from packaging.version import Version

from kollabor.version import get_runtime_version
from kollabor_plugins import registry as plugin_registry
from kollabor_plugins import packages as plugin_packages
from kollabor_plugins.packages import install_stage
from kollabor_webui.server import create_app

ROOT = Path(__file__).resolve().parents[2]


class _EmptyPluginRegistry:
    """Keep these tests focused on package manifests, not Python plugins."""

    discovery = SimpleNamespace(plugin_configs={}, plugin_classes={})
    package_errors: dict[str, str] = {}

    def __init__(self, *args, **kwargs):
        pass

    def discover_classes_only(self):
        return []

    def get_merged_config(self):
        return {}


def _manifest(plugin_id: str = "git", *, builtin: bool = True) -> dict:
    return {
        "format": 1,
        "id": plugin_id,
        "name": "Git fixture",
        "version": "0.1.0",
        "description": "A temporary plugin package used by this test.",
        "kollab": f">={Version(get_runtime_version()).public}",
        "builtin": builtin,
        "web": {"entry": "web/dist/index.js", "style": "web/dist/index.css"},
        "contributes": {"editorPanels": [{"id": plugin_id, "label": "Git"}]},
    }


def _write_bundle(
    bundle_dir: Path,
    plugin_id: str = "git",
    *,
    builtin: bool = True,
    asset_text: str = "export default function setup() {}\n",
    vite_config: bool = False,
) -> Path:
    root = bundle_dir / plugin_id
    web = root / "web"
    dist = web / "dist"
    dist.mkdir(parents=True)
    (dist / "index.js").write_text(asset_text, encoding="utf-8")
    (dist / "index.css").write_text(f"/* {plugin_id} */\n", encoding="utf-8")
    (root / "kollab-plugin.json").write_text(
        json.dumps(_manifest(plugin_id, builtin=builtin)), encoding="utf-8"
    )
    if vite_config:
        (web / "vite.config.mjs").write_text(
            "export default { build: { lib: { entry: 'src/index.js' } } };\n",
            encoding="utf-8",
        )
        (web / "src").mkdir()
        (web / "src" / "index.js").write_text(asset_text, encoding="utf-8")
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
    monkeypatch.setattr(plugin_registry, "_bundled_plugins_dir", lambda: bundle_dir)
    return home, bundle_dir, loose_plugins


def _write_registry(home: Path, data: dict) -> None:
    registry = home / ".kollab" / "plugins.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(data), encoding="utf-8")


def _asset_stage():
    helper_path = ROOT / "scripts" / "bundled_plugin_assets.py"
    assert helper_path.is_file(), "root setup.py has no bundled plugin asset packaging hook"
    module = importlib.import_module("scripts.bundled_plugin_assets")
    return module.stage_bundled_plugin_assets


def test_install_stage_rejects_builtin_id_before_touching_install_state(
    plugin_environment, tmp_path, monkeypatch
):
    home, bundle_dir, _ = plugin_environment
    _write_bundle(bundle_dir)
    plugin_registry._cached_bundled_plugin_packages.cache_clear()

    stage = tmp_path / "staging" / "git"
    stage.mkdir(parents=True)
    sentinel = stage / "staged-file.txt"
    sentinel.write_text("keep staged package", encoding="utf-8")
    monkeypatch.setattr(
        plugin_packages,
        "verify_stage",
        lambda *args, **kwargs: pytest.fail("reserved ids must be checked before stage verification"),
    )

    with pytest.raises(ValueError, match="bundled built-in"):
        install_stage(stage, {"manifest": {"id": "git"}}, "", "")

    assert sentinel.read_text(encoding="utf-8") == "keep staged package"
    assert not (home / ".kollab").exists()
    assert not (home / ".kollab" / "plugins" / "git").exists()


def test_dev_package_shadows_builtin_assets_and_inventory(plugin_environment, tmp_path):
    _, bundle_dir, loose_plugins = plugin_environment
    _write_bundle(bundle_dir, asset_text="export default 'bundled';\n")
    dev_root = _write_bundle(
        tmp_path / "dev-plugins", builtin=False, asset_text="export default 'dev';\n"
    )
    _write_registry(
        Path.home(), {"plugins": {}, "dev": {"git": str(dev_root)}}
    )

    entries = plugin_registry.plugin_entries(loose_plugins)
    bundled = next(item for item in entries if item["id"] == "git" and item["kind"] == "built-in")
    dev = next(item for item in entries if item["id"] == "git@dev")
    assert bundled["shadowed"] is True
    assert dev["kind"] == "dev"

    client = TestClient(create_app(), base_url="http://localhost")
    assert client.get("/plugins/git/web/index.js").status_code == 404
    response = client.get("/plugins/git@dev/web/index.js")
    assert response.status_code == 200
    assert response.text == "export default 'dev';\n"


def test_installed_collision_is_shadowed_and_builtin_assets_win(plugin_environment):
    home, bundle_dir, loose_plugins = plugin_environment
    _write_bundle(bundle_dir, asset_text="export default 'bundled';\n")
    installed = _write_bundle(
        home / ".kollab" / "plugins",
        builtin=False,
        asset_text="export default 'installed';\n",
    )
    _write_registry(
        home,
        {
            "plugins": {
                "git": {
                    "enabled": True,
                    "files_sha256": plugin_packages.files_sha256(installed),
                    "source": "https://example.invalid/git.git",
                    "commit": "a" * 40,
                    "granted": [],
                }
            },
            "dev": {},
        },
    )

    entries = plugin_registry.plugin_entries(loose_plugins)
    installed_entry = next(item for item in entries if item["kind"] == "installed")
    builtin_entry = next(item for item in entries if item["kind"] == "built-in")
    assert installed_entry["shadowed"] is True
    assert builtin_entry["shadowed"] is False

    client = TestClient(create_app(), base_url="http://localhost")
    response = client.get("/plugins/git/web/index.js")
    assert response.status_code == 200
    assert response.text == "export default 'bundled';\n"


def test_root_wheel_asset_stage_uses_frontend_dist_without_mutating_source(tmp_path):
    builder = _asset_stage()
    source = tmp_path / "source"
    package = _write_bundle(source / "bundles" / "plugins", vite_config=True)
    frontend_dist = tmp_path / "frontend-dist"
    prebuilt = frontend_dist / "bundled-plugins" / "git"
    prebuilt.mkdir(parents=True)
    (prebuilt / "index.js").write_text("bundled JS", encoding="utf-8")
    (prebuilt / "index.css").write_text("bundled CSS", encoding="utf-8")
    build_output = tmp_path / "build" / "lib"

    builder(source, build_output, frontend_dist=frontend_dist)

    packaged = build_output / "bundles" / "plugins" / "git" / "web" / "dist"
    assert (packaged / "index.js").read_text(encoding="utf-8") == "bundled JS"
    assert (packaged / "index.css").read_text(encoding="utf-8") == "bundled CSS"
    assert not (package / "web" / "dist").exists()
    assert not (ROOT / "bundles" / "plugins" / "git").exists()


def test_root_asset_stage_rejects_missing_explicit_frontend_assets(tmp_path):
    builder = _asset_stage()
    source = tmp_path / "source"
    _write_bundle(source / "bundles" / "plugins", vite_config=True)

    with pytest.raises((RuntimeError, ValueError), match="bundle|frontend|asset"):
        builder(source, tmp_path / "build", frontend_dist=tmp_path / "missing-dist")


def test_root_asset_stage_uses_assets_carried_by_an_unpacked_sdist(tmp_path):
    builder = _asset_stage()
    source = tmp_path / "unpacked-sdist"
    package = _write_bundle(source / "bundles" / "plugins", vite_config=True)
    # An unpacked sdist has the compiled files in the package tree and no Git metadata.
    (package / "web" / "dist" / "index.js").write_text("sdist JS", encoding="utf-8")
    (package / "web" / "dist" / "index.css").write_text("sdist CSS", encoding="utf-8")
    build_output = tmp_path / "wheel-build"

    builder(source, build_output)

    packaged = build_output / "bundles" / "plugins" / "git" / "web" / "dist"
    assert (packaged / "index.js").read_text(encoding="utf-8") == "sdist JS"
    assert (packaged / "index.css").read_text(encoding="utf-8") == "sdist CSS"


def test_frontend_build_targets_builtin_vite_packages():
    build_script = ROOT / "packages" / "kollabor-webui" / "frontend" / "scripts" / "build.mjs"
    source = build_script.read_text(encoding="utf-8")

    assert "vite.config.mjs" in source
    assert "bundled-plugins" in source
    assert "builtin" in source
