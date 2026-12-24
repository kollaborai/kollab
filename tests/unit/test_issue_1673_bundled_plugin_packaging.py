"""Issue 1673 regression coverage for bundled plugin collisions and packaging."""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from kollabor_webui.server import create_app
from packaging.version import Version

from kollabor.version import get_runtime_version
from kollabor_plugins import packages as plugin_packages
from kollabor_plugins import registry as plugin_registry
from kollabor_plugins.packages import install_stage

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
    plugin_registry._cached_bundled_plugin_packages.cache_clear()
    monkeypatch.setattr(plugin_registry, "PluginRegistry", _EmptyPluginRegistry)
    monkeypatch.setattr(plugin_registry, "_bundled_plugins_dir", lambda: bundle_dir)
    try:
        yield home, bundle_dir, loose_plugins
    finally:
        plugin_registry._cached_bundled_plugin_packages.cache_clear()


def _write_registry(home: Path, data: dict) -> None:
    registry = home / ".kollab" / "plugins.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(data), encoding="utf-8")


def _asset_module():
    helper_path = ROOT / "scripts" / "bundled_plugin_assets.py"
    assert helper_path.is_file(), "root setup.py has no bundled plugin asset packaging hook"
    return importlib.import_module("scripts.bundled_plugin_assets")


def _asset_stage():
    return _asset_module().stage_bundled_plugin_assets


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

    with TestClient(create_app(), base_url="http://localhost") as client:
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

    with TestClient(create_app(), base_url="http://localhost") as client:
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
    assert (
        package / "web" / "dist" / "index.js"
    ).read_text(encoding="utf-8") == "export default function setup() {}\n"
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
    scripts = ROOT / "packages" / "kollabor-webui" / "frontend" / "scripts"
    build_script = scripts / "build.mjs"
    plugin_builder = scripts / "build-bundled-plugins.mjs"
    source = build_script.read_text(encoding="utf-8")
    source += plugin_builder.read_text(encoding="utf-8")

    assert "buildBundledPluginAssets" in source
    assert "vite.config.mjs" in source
    assert "bundled-plugins" in source
    assert "builtin" in source


def test_root_asset_stage_builds_in_temporary_frontend_output(tmp_path, monkeypatch):
    module = _asset_module()
    source = tmp_path / "checkout"
    source.mkdir()
    (source / ".git").write_text("worktree", encoding="utf-8")
    package = _write_bundle(source / "bundles" / "plugins", vite_config=True)
    frontend = source / "packages" / "kollabor-webui" / "frontend"
    frontend.mkdir(parents=True)
    (frontend / "package.json").write_text("{}", encoding="utf-8")
    (frontend / "package-lock.json").write_text("{}", encoding="utf-8")
    calls = []

    def fake_npm(command, **kwargs):
        calls.append(command)
        if command[1:3] == ["run", "build"]:
            output = Path(command[command.index("--outDir") + 1]) / "bundled-plugins" / "git"
            output.mkdir(parents=True)
            (output / "index.js").write_text("built JS", encoding="utf-8")
            (output / "index.css").write_text("built CSS", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(module.shutil, "which", lambda name: "/fake/npm")
    monkeypatch.setattr(module.subprocess, "run", fake_npm)
    build_output = tmp_path / "build" / "lib"

    module.stage_bundled_plugin_assets(source, build_output)

    assert [command[1] for command in calls] == ["ci", "run"]
    packaged = build_output / "bundles" / "plugins" / "git" / "web" / "dist"
    assert (packaged / "index.js").read_text(encoding="utf-8") == "built JS"
    assert (package / "web" / "dist" / "index.js").read_text(encoding="utf-8").startswith(
        "export default"
    )


def test_root_asset_stage_skips_npm_without_builtin_web_packages(tmp_path, monkeypatch):
    module = _asset_module()
    source = tmp_path / "source"
    _write_bundle(source / "bundles" / "plugins", builtin=False, vite_config=True)
    monkeypatch.setattr(
        module.shutil, "which", lambda name: pytest.fail("non-built-in plugins must not invoke npm")
    )

    assert module.stage_bundled_plugin_assets(source, tmp_path / "build") == []
    assert not (tmp_path / "build").exists()


def test_frontend_builder_compiles_only_builtin_vite_plugins(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    if Path(node).resolve().name == "mise":
        lookup_env = {key: value for key, value in os.environ.items() if key != "HOME"}
        lookup = subprocess.run(
            [str(Path(node).resolve()), "which", "node"],
            check=False,
            capture_output=True,
            text=True,
            env=lookup_env,
            timeout=30,
        )
        if lookup.returncode:
            pytest.skip(f"Cannot resolve the direct Node executable: {lookup.stderr}")
        node = lookup.stdout.strip()
    plugin_root = tmp_path / "bundles" / "plugins"
    _write_bundle(plugin_root, "git", vite_config=True)
    _write_bundle(plugin_root, "example", builtin=False, vite_config=True)
    node_modules = tmp_path / "node_modules"
    node_modules.mkdir()
    output = tmp_path / "frontend-dist"
    builder = (
        ROOT
        / "packages"
        / "kollabor-webui"
        / "frontend"
        / "scripts"
        / "build-bundled-plugins.mjs"
    )
    script = """
import { mkdirSync, writeFileSync } from "node:fs";
const { buildBundledPluginAssets } = await import(process.env.KOLLAB_PLUGIN_BUILDER);
const built = await buildBundledPluginAssets({
  pluginRoot: process.env.KOLLAB_PLUGIN_ROOT,
  outDir: process.env.KOLLAB_PLUGIN_OUT,
  toolchainNodeModules: process.env.KOLLAB_NODE_MODULES,
  build: async (options) => {
    mkdirSync(options.build.outDir, { recursive: true });
    writeFileSync(`${options.build.outDir}/index.js`, "compiled JS");
    writeFileSync(`${options.build.outDir}/index.css`, "compiled CSS");
  },
});
process.stdout.write(JSON.stringify(built));
"""
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        check=False,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "KOLLAB_PLUGIN_BUILDER": builder.as_uri(),
            "KOLLAB_PLUGIN_ROOT": str(plugin_root),
            "KOLLAB_PLUGIN_OUT": str(output),
            "KOLLAB_NODE_MODULES": str(node_modules),
        },
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["git"]
    assert (
        output / "bundled-plugins" / "git" / "index.js"
    ).read_text(encoding="utf-8") == "compiled JS"
    assert not (output / "bundled-plugins" / "example").exists()


def test_binary_verifier_checks_builtin_assets_only(tmp_path):
    from scripts.build_binary import verify_bundled_plugin_assets

    wheel = tmp_path / "kollab-fixture.whl"
    nonbuiltin = _manifest("example", builtin=False)
    builtin = _manifest("git", builtin=True)
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("bundles/plugins/example/kollab-plugin.json", json.dumps(nonbuiltin))
        archive.writestr("bundles/plugins/git/kollab-plugin.json", json.dumps(builtin))
        archive.writestr("bundles/plugins/git/web/dist/index.js", "entry")
        archive.writestr("bundles/plugins/git/web/dist/index.css", "style")

    verify_bundled_plugin_assets([wheel])

    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("bundles/plugins/git/kollab-plugin.json", json.dumps(builtin))
        archive.writestr("bundles/plugins/git/web/dist/index.js", "entry")
    with pytest.raises(SystemExit, match="missing bundled plugin asset"):
        verify_bundled_plugin_assets([wheel])


def test_setup_loads_without_the_checkout_on_the_import_path(tmp_path):
    """An isolated build runs setup.py without the checkout on sys.path."""
    # The test environment need not have setuptools, so stand-ins replace it.
    script = """
import runpy, sys, types
names = ("setuptools", "setuptools.command", "setuptools.command.build_py", "setuptools.command.sdist")
modules = {name: types.ModuleType(name) for name in names}
modules["setuptools"].setup = lambda **kwargs: print(sorted(kwargs["cmdclass"]))
modules["setuptools.command.build_py"].build_py = type("build_py", (), {})
modules["setuptools.command.sdist"].sdist = type("sdist", (), {})
sys.modules.update(modules)
runpy.run_path(sys.argv[1])
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(ROOT / "setup.py")],
        check=False,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['build_py', 'sdist']"
