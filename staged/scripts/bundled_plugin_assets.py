"""Stage built-in plugin web assets in wheel and sdist build outputs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_PLUGIN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\Z")


@dataclass(frozen=True)
class _BuiltinWebPackage:
    plugin_id: str
    package_root: Path
    assets: tuple[Path, ...]
    has_vite_config: bool


def _asset_paths(manifest: dict, plugin_id: str) -> tuple[Path, ...]:
    web = manifest.get("web")
    if web is None:
        return ()
    if not isinstance(web, dict) or set(web) - {"entry", "style"}:
        raise ValueError(f"Built-in plugin {plugin_id} has an invalid web manifest")

    assets: list[Path] = []
    for field in ("entry", "style"):
        value = web.get(field)
        if value is None:
            continue
        if not isinstance(value, str) or "\\" in value:
            raise ValueError(f"Built-in plugin {plugin_id} has an invalid web {field}")
        asset = PurePosixPath(value)
        if (
            asset.is_absolute()
            or asset.as_posix() != value
            or len(asset.parts) < 3
            or asset.parts[:2] != ("web", "dist")
            or any(part in {"", ".", ".."} for part in asset.parts)
        ):
            raise ValueError(f"Built-in plugin {plugin_id} has an invalid web {field}")
        assets.append(Path(*asset.parts[2:]))
    return tuple(assets)


def _builtin_web_packages(source_root: Path) -> list[_BuiltinWebPackage]:
    plugin_dir = source_root / "bundles" / "plugins"
    if not plugin_dir.exists():
        return []
    if plugin_dir.is_symlink() or not plugin_dir.is_dir():
        raise ValueError("Bundled plugin source directory must be a real directory")

    packages: list[_BuiltinWebPackage] = []
    for package_root in sorted(plugin_dir.iterdir(), key=lambda item: item.name):
        if package_root.is_symlink():
            raise ValueError(f"Bundled plugin source must not be a symlink: {package_root.name}")
        if not package_root.is_dir():
            continue
        manifest_path = package_root / "kollab-plugin.json"
        if manifest_path.is_symlink():
            raise ValueError(f"Bundled plugin manifest must not be a symlink: {package_root.name}")
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Bundled plugin manifest is invalid: {package_root.name}") from exc
        if not isinstance(manifest, dict):
            raise ValueError(f"Bundled plugin manifest is invalid: {package_root.name}")
        if "builtin" in manifest and type(manifest["builtin"]) is not bool:
            raise ValueError(f"Bundled plugin builtin flag is invalid: {package_root.name}")
        if manifest.get("builtin") is not True:
            continue

        plugin_id = manifest.get("id")
        if (
            not isinstance(plugin_id, str)
            or not _PLUGIN_ID.fullmatch(plugin_id)
            or package_root.name != plugin_id
        ):
            raise ValueError(f"Bundled plugin id is invalid: {package_root.name}")
        web_root = package_root / "web"
        if web_root.is_symlink():
            raise ValueError(f"Built-in plugin web directory must not be a symlink: {plugin_id}")
        assets = _asset_paths(manifest, plugin_id)
        if not assets:
            continue
        config = web_root / "vite.config.mjs"
        if config.is_symlink():
            raise ValueError(f"Built-in plugin Vite config must not be a symlink: {plugin_id}")
        packages.append(
            _BuiltinWebPackage(plugin_id, package_root, assets, config.is_file())
        )
    return packages


def _validate_dist(directory: Path, package: _BuiltinWebPackage, source: str) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"{source} bundle is missing for built-in plugin {package.plugin_id}")
    if any(path.is_symlink() for path in directory.rglob("*")):
        raise ValueError(f"{source} bundle contains a symlink for built-in plugin {package.plugin_id}")
    for asset in package.assets:
        path = directory / asset
        if not path.is_file():
            raise ValueError(
                f"{source} bundle is missing {asset.as_posix()} for built-in plugin {package.plugin_id}"
            )


def _copy_dist(source: Path, output_root: Path, package: _BuiltinWebPackage) -> list[Path]:
    destination = output_root / "bundles" / "plugins" / package.plugin_id / "web" / "dist"
    if destination.is_symlink():
        raise ValueError(f"Build output is a symlink for built-in plugin {package.plugin_id}")
    if destination.exists():
        if destination.is_dir():
            shutil.rmtree(destination)
        else:
            destination.unlink()
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
    return sorted(path for path in destination.rglob("*") if path.is_file())


def _run_frontend(command: list[str], frontend: Path) -> None:
    try:
        result = subprocess.run(
            command,
            cwd=frontend,
            check=False,
            timeout=300,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Could not run {command[0]} for bundled plugin assets: {exc}") from exc
    if result.returncode:
        detail = f"\n{result.stdout.strip()}" if result.stdout else ""
        raise RuntimeError(
            f"{command[0]} command failed ({result.returncode}) while building bundled plugin assets{detail}"
        )


def _frontend_dist_from_environment(frontend_dist: Path | str | None) -> Path | None:
    if frontend_dist is not None:
        raw = str(frontend_dist)
    else:
        raw = os.environ.get("KOLLAB_FRONTEND_DIST")
    if raw is None:
        return None
    if not raw.strip():
        raise ValueError("KOLLAB_FRONTEND_DIST must name a frontend output directory")
    directory = Path(raw)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("KOLLAB_FRONTEND_DIST must name an existing frontend output directory")
    return directory


def stage_bundled_plugin_assets(
    source_root: Path | str,
    build_output: Path | str,
    *,
    frontend_dist: Path | str | None = None,
) -> list[Path]:
    """Copy compiled built-in web packages into a wheel or sdist build tree.

    Explicit ``KOLLAB_FRONTEND_DIST`` output is authoritative. Without it, an
    unpacked sdist may reuse its carried ``web/dist`` files; a source checkout
    builds in a temporary directory so no generated assets land in the checkout.
    """

    source_root = Path(source_root).resolve()
    raw_output = Path(build_output)
    if raw_output.is_symlink():
        raise ValueError("Build output must not be a symlink")
    output_root = raw_output.resolve()
    if output_root == source_root:
        raise ValueError("Bundled plugin assets must be staged outside the source root")

    packages = _builtin_web_packages(source_root)
    if not packages:
        return []

    output_root.mkdir(parents=True, exist_ok=True)
    prebuilt = _frontend_dist_from_environment(frontend_dist)
    if prebuilt is not None:
        outputs: list[Path] = []
        for package in packages:
            plugin_dist = prebuilt / "bundled-plugins" / package.plugin_id
            _validate_dist(plugin_dist, package, "Frontend")
            outputs.extend(_copy_dist(plugin_dist, output_root, package))
        return outputs

    source_dist: dict[str, Path] = {}
    if not (source_root / ".git").exists():
        for package in packages:
            plugin_dist = package.package_root / "web" / "dist"
            if plugin_dist.exists():
                _validate_dist(plugin_dist, package, "Source distribution")
                source_dist[package.plugin_id] = plugin_dist
        if len(source_dist) == len(packages):
            outputs = []
            for package in packages:
                outputs.extend(_copy_dist(source_dist[package.plugin_id], output_root, package))
            return outputs

    missing = [package for package in packages if package.plugin_id not in source_dist]
    for package in missing:
        if not package.has_vite_config:
            raise RuntimeError(
                f"Built-in plugin {package.plugin_id} needs web/dist assets or web/vite.config.mjs"
            )

    frontend = source_root / "packages" / "kollabor-webui" / "frontend"
    if not (frontend / "package.json").is_file():
        raise RuntimeError("Frontend source is missing; supply KOLLAB_FRONTEND_DIST")
    npm = shutil.which("npm")
    if npm is None:
        raise RuntimeError("npm is required to build bundled plugin assets; supply KOLLAB_FRONTEND_DIST")

    outputs = []
    with tempfile.TemporaryDirectory(prefix="kollab-bundled-plugin-assets-") as temporary:
        temporary_dist = Path(temporary) / "dist"
        lockfile = frontend / "package-lock.json"
        install = [npm, "ci"] if lockfile.is_file() else [npm, "install"]
        _run_frontend([*install, "--ignore-scripts", "--no-audit", "--no-fund"], frontend)
        _run_frontend(
            [npm, "run", "build", "--", "--outDir", str(temporary_dist)], frontend
        )
        for package in packages:
            if package.plugin_id in source_dist:
                plugin_dist = source_dist[package.plugin_id]
            else:
                plugin_dist = temporary_dist / "bundled-plugins" / package.plugin_id
                _validate_dist(plugin_dist, package, "Frontend build")
            outputs.extend(_copy_dist(plugin_dist, output_root, package))
    return outputs
