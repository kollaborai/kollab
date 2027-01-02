"""Reviewed first-party Creator package lifecycle.

Other bundled surfaces retain the existing no-capability lifecycle. A reviewed
bundle is never a user-installed package and cannot be updated/removed as one.
"""
from pathlib import Path

from kollabor_config.file_lock import locked_file
from kollabor_config.plugin_runs import inactive_agent_runs

from .packages import _read_registry, _write_json, files_sha256, validate_manifest

CREATOR_ID = "create-plugin"
# Agents without tools, and its document panels: they read and save text files in the folder the person picked.
CREATOR_USES = ["agents", "files:the text files in the folder you pick"]


def review_bundle(home: Path, registry: dict, plugin_id: str):
    # Set once at start. get_runtime_version() starts git each time, and this runs for every plugin file served.
    from kollabor.version import __version__

    from .registry import bundled_plugin_package_root

    if plugin_id != CREATOR_ID or plugin_id in registry["plugins"] or plugin_id in registry["dev"]:
        raise ValueError("Bundled Creator is unavailable or shadowed")
    root = bundled_plugin_package_root(plugin_id)
    if root is None:
        raise ValueError("Bundled Creator is unavailable")
    manifest = validate_manifest(root, __version__)
    if (manifest.get("builtin") is not True or manifest.get("id") != CREATOR_ID
            or manifest.get("uses") != CREATOR_USES or not manifest.get("engine")
            or manifest.get("services") or manifest.get("python") or manifest.get("settings")
            or any(path.is_symlink() for path in root.rglob("*"))):
        raise ValueError("Bundled Creator package requires its supported review")
    return root, manifest, files_sha256(root)


def approved_bundle(home: Path, registry: dict, plugin_id: str):
    root, _, digest = review_bundle(home, registry, plugin_id)
    records = registry.get("bundled_approvals", {})
    record = records.get(plugin_id) if isinstance(records, dict) else None
    if (not isinstance(record, dict) or record.get("enabled") is not True
            or record.get("files_sha256") != digest or record.get("granted") != CREATOR_USES):
        raise ValueError("Bundled Creator is disabled or needs package review")
    return root, record


def set_bundle_approval(home: Path, plugin_id: str, *, digest: str | None, grants: list[str]):
    """Exact review must originate from the local user route; None revokes."""
    if plugin_id != CREATOR_ID:
        raise ValueError("Unknown bundled approval")
    path = home / "plugins.json"
    run_path = home / "plugin-data" / plugin_id / "run" / "runs.json"
    with inactive_agent_runs(run_path):
        with locked_file(home / "plugins.json.lock", private=True):
            registry = _read_registry(path)
            records = registry.setdefault("bundled_approvals", {})
            if not isinstance(records, dict):
                raise ValueError("Invalid bundled approval registry")
            if digest is None:
                if grants:
                    raise ValueError("Revocation must not grant capabilities")
                records.pop(plugin_id, None)
            else:
                _, _, latest = review_bundle(home, registry, plugin_id)
                if digest != latest or grants != CREATOR_USES:
                    raise ValueError("Bundled Creator review changed or grants differ")
                records[plugin_id] = {"enabled": True, "files_sha256": latest, "granted": list(CREATOR_USES)}
            _write_json(path, registry)
