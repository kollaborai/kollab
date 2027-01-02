"""Git sources for installable plugin packages."""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from kollabor_config import proc_ctl
from kollabor_config.atomic_write import write_text_atomic
from kollabor_config.file_lock import locked_file

from .redaction import contains_sensitive_text, redact_sensitive_text

logger = logging.getLogger(__name__)

_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z", re.ASCII)
_SCP_SOURCE = re.compile(r"git@[A-Za-z0-9.-]+:[^\s?#]+\Z", re.ASCII)


def secret_key(plugin_id: str, name: str) -> str:
    """Where a plugin's secret is stored: its own slot, never a model key or another plugin's.

    Model keys are stored under the profile's name; the leading unit separator is a character nobody
    can type into one, so the two can never meet.
    """
    return f"\x1fplugin:{plugin_id}:{name}"


def parse_git_source(source: str) -> tuple[str, str | None]:
    """Validate an install source without echoing a potentially secret URL.

    A ref, when supplied, is resolved to a branch or tag by the installer; this
    function only checks its syntax. Local paths are reserved for dev mode.
    """
    if not isinstance(source, str) or not source or any(c.isspace() for c in source):
        raise ValueError("Invalid plugin Git source")
    url, separator, ref = source.partition("#")
    if separator and not _REF.fullmatch(ref):
        raise ValueError("Invalid plugin Git ref")
    if _SCP_SOURCE.fullmatch(url):
        return url, ref if separator else None
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme in {"https", "ssh"}
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
            and not parts.query
            and not parts.fragment
            and bool(parts.path and parts.path != "/")
            and parts.port != 0
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Invalid plugin Git source")
    return url, ref if separator else None


_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,39}\Z", re.ASCII)
_SERVICE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z", re.ASCII)
_SYMBOL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z", re.ASCII)
_PLUGIN_USE_KIND = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z", re.ASCII)
_PLUGIN_USE_DETAIL = re.compile(r"[A-Za-z0-9_./,-]{1,256}\Z", re.ASCII)
_PLUGIN_USE_INVISIBLE = re.compile(r"[\u200b\u202a-\u202e\u2066-\u2069]")
_MANIFEST_KEYS = {
    "format",
    "builtin",
    "id",
    "name",
    "version",
    "description",
    "kollab",
    "python",
    "engine",
    "services",
    "web",
    "contributes",
    "agents",
    "skills",
    "commands",
    "hooks",
    "mcp",
    "settings",
    "uses",
    "surface",
}
PLUGIN_SURFACES = ("both", "terminal", "web")
_SERVICE_KEYS = {"command", "autostart", "restart", "stop_timeout_s", "heartbeat_s", "secrets"}
_MAX_SERVICE_SECONDS = 86400
_MAX_MANIFEST_STRING = 4096
_MAX_PLUGIN_MANIFEST_BYTES = 1_048_576
_MAX_PLUGIN_SERVICES = 128
_MAX_PLUGIN_SERVICE_SECRETS = 64
_MAX_PLUGIN_USES = 256
_MAX_PLUGIN_CONTRIBUTIONS = 256
_MAX_PLUGIN_SETTINGS = 256
_MAX_PLUGIN_SETTING_OPTIONS = 256
_MAX_PLUGIN_OPTION_LABELS = 256
_MAX_PLUGIN_SETTINGS_BYTES = 1_048_576
_MAX_PLUGIN_ARCHIVE_BYTES = 64 * 1024 * 1024
_MAX_PLUGIN_ARCHIVE_FILES = 10_000
_PLUGIN_ARCHIVE_MEMORY_BYTES = 4 * 1024 * 1024
_PLUGIN_ARCHIVE_READ_BYTES = 64 * 1024


class ManifestReviewLimitError(ValueError):
    """A manifest exceeds a limit that the review UI can display."""


def _normalize_plugin_use(value: object) -> str | None:
    if isinstance(value, str) and value in {"agents", "agents:unattended"}:
        return value
    if (
        not isinstance(value, str)
        or len(value) > 1024
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
        or _PLUGIN_USE_INVISIBLE.search(value)
    ):
        return None
    if value.startswith("secret:"):
        secret = value[7:]
        return value if len(secret) <= 64 and _SYMBOL.fullmatch(secret) else None
    if contains_sensitive_text(value):
        return None
    kind, separator, detail = value.partition(":")
    if separator and kind in {"run", "net", "files"}:
        if not detail or len(detail) > 1000:
            return None
        return value
    if separator and _PLUGIN_USE_KIND.fullmatch(kind) and _PLUGIN_USE_DETAIL.fullmatch(detail):
        return value
    return None


def _validate_settings_review_limits(path: Path) -> None:
    try:
        if path.stat().st_size > _MAX_PLUGIN_SETTINGS_BYTES:
            raise ManifestReviewLimitError("Plugin settings file exceeds the review size limit")
        settings = json.loads(path.read_text(encoding="utf-8"))
    except ManifestReviewLimitError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid plugin settings JSON") from exc
    widgets = settings.get("widgets") if isinstance(settings, dict) else None
    if not isinstance(widgets, list):
        raise ValueError("Invalid settings widgets")
    if len(widgets) > _MAX_PLUGIN_SETTINGS:
        raise ManifestReviewLimitError(f"Plugin settings list exceeds {_MAX_PLUGIN_SETTINGS} widgets")
    for widget in widgets:
        if not isinstance(widget, dict):
            continue
        options = widget.get("options")
        if isinstance(options, list) and len(options) > _MAX_PLUGIN_SETTING_OPTIONS:
            raise ManifestReviewLimitError(
                f"Plugin setting exceeds {_MAX_PLUGIN_SETTING_OPTIONS} options"
            )
        labels = widget.get("option_labels")
        if isinstance(labels, dict) and len(labels) > _MAX_PLUGIN_OPTION_LABELS:
            raise ManifestReviewLimitError(
                f"Plugin setting exceeds {_MAX_PLUGIN_OPTION_LABELS} option labels"
            )


def _check_manifest_string_lengths(value: object) -> None:
    """Reject oversized strings anywhere in untrusted manifest data, including nested keys."""
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, str):
            if len(current) > _MAX_MANIFEST_STRING:
                raise ManifestReviewLimitError(f"Manifest string exceeds {_MAX_MANIFEST_STRING} characters")
        elif isinstance(current, dict):
            pending.extend(current.keys())
            pending.extend(current.values())
        elif isinstance(current, list):
            pending.extend(current)


def stop_timeout(service: object) -> float:
    """A service's stop grace in seconds; anything unusable falls back to the 30 s default."""
    value = service.get("stop_timeout_s", 30) if isinstance(service, dict) else 30
    if type(value) not in (int, float) or not 0 < value <= _MAX_SERVICE_SECONDS:
        return 30.0
    return float(value)


def heartbeat_seconds(service: object) -> float | None:
    """A service's heartbeat interval in seconds, or None when absent or out of the manifest bound."""
    value = service.get("heartbeat_s") if isinstance(service, dict) else None
    if type(value) not in (int, float) or not 0 < value <= _MAX_SERVICE_SECONDS:
        return None
    return float(value)


_CONTRIBUTION_KEYS = {
    "menu",
    "views",
    "pages",
    "modals",
    "slash",
    "renderers",
    "editorPanels",
}
_CONTRIBUTION_IDENTITY_FIELDS = ("id", "name", "tool", "tag")
_CONTRIBUTION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
_RENDERER_TAG_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z", re.ASCII)


def _has_single_contribution_identity(value: object, *, required: str | None = None) -> bool:
    if isinstance(value, str):
        return bool(_CONTRIBUTION_ID.fullmatch(value)) and required is None
    if not isinstance(value, dict):
        return False
    identities = [field for field in _CONTRIBUTION_IDENTITY_FIELDS if field in value]
    if len(identities) != 1:
        return False
    identity = identities[0]
    identity_value = value[identity]
    return (
        isinstance(identity_value, str)
        and bool(_CONTRIBUTION_ID.fullmatch(identity_value))
        and (required is None or identity == required)
    )


def _is_valid_renderer_declaration(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if _has_single_contribution_identity(value, required="tool"):
        return isinstance(value.get("tool"), str) and bool(_CONTRIBUTION_ID.fullmatch(value["tool"]))
    if _has_single_contribution_identity(value, required="tag"):
        return isinstance(value.get("tag"), str) and bool(_RENDERER_TAG_NAME.fullmatch(value["tag"]))
    return False


def _within(root: Path, value: object, label: str) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError(f"Invalid {label} path")
    path = Path(value)
    if path.is_absolute() or not (root / path).resolve().is_relative_to(root):
        raise ValueError(f"{label} path must resolve inside the plugin")
    resolved = root / path
    if not resolved.exists():
        raise ValueError(f"{label} path does not exist")
    return resolved


def validate_manifest(root: Path, kollab_version: str) -> dict:
    """Read and validate a package manifest without executing its code."""
    root = Path(root).resolve()
    manifest_path = _within(root, "kollab-plugin.json", "manifest")
    try:
        manifest_size = manifest_path.stat().st_size
    except OSError as exc:
        raise ValueError("Invalid plugin manifest JSON") from exc
    if manifest_size > _MAX_PLUGIN_MANIFEST_BYTES:
        raise ManifestReviewLimitError("Plugin manifest is too large")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid plugin manifest JSON") from exc
    if not isinstance(manifest, dict):
        raise ValueError("Plugin manifest must be an object")
    _check_manifest_string_lengths(manifest)
    try:
        required = manifest.get("kollab")
        if not isinstance(required, str) or not required:
            raise ValueError("Missing kollab version range")
        if Version(kollab_version) not in SpecifierSet(required):
            raise ValueError(f"Plugin requires kollab {required}")
    except (InvalidSpecifier, InvalidVersion) as exc:
        raise ValueError("Invalid kollab version range") from exc
    if type(manifest.get("format")) is not int or manifest["format"] != 1:
        raise ValueError("Unsupported plugin format")
    unknown = set(manifest) - _MANIFEST_KEYS
    if unknown:
        raise ValueError(f"Unknown manifest keys: {', '.join(sorted(unknown))}".lower())

    if "builtin" in manifest and type(manifest["builtin"]) is not bool:
        raise ValueError("Invalid plugin builtin flag")
    plugin_id = manifest.get("id")
    if not isinstance(plugin_id, str) or not _ID.fullmatch(plugin_id):
        raise ValueError("Invalid plugin id")
    for field in ("name", "version", "description"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Invalid plugin {field}")
    if "surface" in manifest and manifest["surface"] not in PLUGIN_SURFACES:
        raise ValueError("Invalid plugin surface")
    uses = manifest.get("uses", [])
    if not isinstance(uses, list):
        raise ValueError("Invalid uses")
    if len(uses) > _MAX_PLUGIN_USES:
        raise ManifestReviewLimitError(f"Plugin manifest exceeds {_MAX_PLUGIN_USES} uses")
    if any(_normalize_plugin_use(item) is None for item in uses):
        raise ValueError("Invalid uses")
    for field in ("python", "engine"):
        if field in manifest:
            value = manifest[field]
            if not isinstance(value, str) or value.count(":") != 1:
                raise ValueError(f"Invalid {field} entry")
            path, symbol = value.split(":")
            if not _SYMBOL.fullmatch(symbol):
                raise ValueError(f"Invalid {field} symbol")
            if not _within(root, path, field).is_file():
                raise ValueError(f"{field} entry must be a file")
    for field in ("agents", "skills", "commands", "hooks", "mcp", "settings"):
        if field in manifest:
            path = _within(root, manifest[field], field)
            if field == "settings":
                _validate_settings_review_limits(path)
    web = manifest.get("web", {})
    if not isinstance(web, dict) or set(web) - {"entry", "style"}:
        raise ValueError("Invalid web keys")
    for field, value in web.items():
        path = _within(root, value, f"web {field}")
        if not path.is_file() or not path.resolve().is_relative_to((root / "web" / "dist").resolve()):
            raise ValueError("web assets must be files inside web/dist")
    contributes = manifest.get("contributes", {})
    if not isinstance(contributes, dict) or set(contributes) - _CONTRIBUTION_KEYS:
        raise ValueError("Invalid contributes keys")
    if any(not isinstance(value, list) for value in contributes.values()):
        raise ValueError("Invalid contributes entries")
    editor_panel_ids: set[str] = set()
    for kind, items in contributes.items():
        if len(items) > _MAX_PLUGIN_CONTRIBUTIONS:
            raise ManifestReviewLimitError(
                f"Plugin manifest exceeds {_MAX_PLUGIN_CONTRIBUTIONS} {kind} contributions"
            )
        for item in items:
            if kind == "editorPanels":
                if (
                    not isinstance(item, dict)
                    or set(item) != {"id", "label"}
                    or not isinstance(item.get("id"), str)
                    or not _CONTRIBUTION_ID.fullmatch(item["id"])
                    or not isinstance(item.get("label"), str)
                    or not item["label"].strip()
                ):
                    raise ValueError("Invalid editorPanels declaration")
                if item["id"] in editor_panel_ids:
                    raise ValueError("Duplicate editorPanels id")
                editor_panel_ids.add(item["id"])
                continue
            if not (
                _is_valid_renderer_declaration(item)
                if kind == "renderers"
                else _has_single_contribution_identity(item, required="id" if kind == "menu" else None)
            ):
                raise ValueError("Invalid contributes identity")
    services = manifest.get("services", {})
    if not isinstance(services, dict):
        raise ValueError("Invalid services")
    if len(services) > _MAX_PLUGIN_SERVICES:
        raise ManifestReviewLimitError(f"Plugin manifest exceeds {_MAX_PLUGIN_SERVICES} services")
    for name, service in services.items():
        if not isinstance(name, str) or not _SERVICE.fullmatch(name) or not isinstance(service, dict):
            raise ValueError("Invalid service name or definition")
        if set(service) - _SERVICE_KEYS:
            raise ValueError("Unknown service keys")
        command = service.get("command")
        if not isinstance(command, list) or not command or any(not isinstance(x, str) or not x for x in command):
            raise ValueError("Invalid service command")
        if service.get("restart", "on-failure") not in {"on-failure", "always", "never"}:
            raise ValueError("Invalid service restart")
        if "autostart" in service and type(service["autostart"]) is not bool:
            raise ValueError("Invalid service autostart")
        for key in ("stop_timeout_s", "heartbeat_s"):
            # Bounded so float() and deadline math never overflow (one day is plenty).
            value = service.get(key, 1)
            if type(value) not in (int, float) or not 0 < value <= _MAX_SERVICE_SECONDS:
                raise ValueError(f"Invalid service {key}")
        secrets = service.get("secrets", [])
        if not isinstance(secrets, list):
            raise ValueError("Undeclared service secret")
        if len(secrets) > _MAX_PLUGIN_SERVICE_SECRETS:
            raise ManifestReviewLimitError(
                f"Plugin service exceeds {_MAX_PLUGIN_SERVICE_SECRETS} secrets"
            )
        if any(not isinstance(x, str) or f"secret:{x}" not in uses for x in secrets):
            raise ValueError("Undeclared service secret")
    for path in root.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(root):
            raise ValueError("Symlink must resolve inside the plugin")
    return manifest


_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z", re.ASCII)


def _git(*args: str) -> bytes:
    completed = subprocess.run(["git", *args], capture_output=True, check=False)
    if completed.returncode:
        diagnostic = completed.stderr.decode("utf-8", "replace")[:4096]
        # URLs may contain arbitrary credentials in userinfo, paths, or queries.
        diagnostic = redact_sensitive_text(
            diagnostic, replacement="[REDACTED]", url_replacement="[redacted URL]"
        ).strip()
        message = f"Git {args[0]} failed (exit {completed.returncode})"
        raise ValueError(f"{message}: {diagnostic}" if diagnostic else message)
    return completed.stdout


def _write_bounded_git_archive(clone: Path, commit: str, archive: BinaryIO) -> None:
    """Stream a Git archive to bounded storage, stopping once its byte limit is crossed."""
    process = proc_ctl.start_child(
        ["git", "-C", str(clone), "archive", "--format=tar", commit],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    diagnostic = bytearray()

    def drain_stderr() -> None:
        while chunk := process.stderr.read(4096):
            remaining = 4096 - len(diagnostic)
            if remaining > 0:
                diagnostic.extend(chunk[:remaining])

    stderr_reader = threading.Thread(target=drain_stderr, daemon=True)
    stderr_reader.start()
    archive_size = 0
    oversized = False
    try:
        while True:
            read_size = min(_PLUGIN_ARCHIVE_READ_BYTES, _MAX_PLUGIN_ARCHIVE_BYTES - archive_size + 1)
            chunk = process.stdout.read(read_size)
            if not chunk:
                break
            if archive_size + len(chunk) > _MAX_PLUGIN_ARCHIVE_BYTES:
                oversized = True
                try:
                    proc_ctl.kill_tree(process.pid, proc_ctl.HARD)
                except OSError:
                    pass
                break
            if archive.write(chunk) != len(chunk):
                raise OSError("Could not write plugin source archive")
            archive_size += len(chunk)
    except BaseException:
        try:
            proc_ctl.kill_tree(process.pid, proc_ctl.HARD)
        except OSError:
            pass
        raise
    finally:
        process.stdout.close()
        return_code = process.wait()
        stderr_reader.join()
        process.stderr.close()

    if oversized:
        raise ManifestReviewLimitError(
            f"Plugin source archive exceeds {_MAX_PLUGIN_ARCHIVE_BYTES} bytes"
        )
    if return_code:
        detail = redact_sensitive_text(
            diagnostic.decode("utf-8", "replace"),
            replacement="[REDACTED]",
            url_replacement="[redacted URL]",
        ).strip()
        message = f"Git archive failed (exit {return_code})"
        raise ValueError(f"{message}: {detail}" if detail else message)


def _check_git_archive_file_count(archive: BinaryIO) -> None:
    """Count archive files before extraction; archive bytes are already bounded."""
    archive.seek(0)
    file_count = 0
    try:
        with tarfile.open(fileobj=archive, mode="r|") as tar:
            for member in tar:
                if member.isdir():
                    continue
                file_count += 1
                if file_count > _MAX_PLUGIN_ARCHIVE_FILES:
                    raise ManifestReviewLimitError(
                        f"Plugin source archive exceeds {_MAX_PLUGIN_ARCHIVE_FILES} files"
                    )
    except (tarfile.TarError, EOFError) as exc:
        raise ValueError("Invalid plugin source archive") from exc


def resolve_git_commit(url: str, ref: str | None) -> str:
    """Resolve exactly one remote branch or tag, or the remote's HEAD."""
    lines = _git("ls-remote", "--", url).decode("utf-8", "strict").splitlines()
    refs = {}
    for line in lines:
        parts = line.split("\t", 1)
        if len(parts) == 2 and _COMMIT.fullmatch(parts[0]):
            refs[parts[1]] = parts[0]
    if ref is None:
        commit = refs.get("HEAD")
    else:
        branch = refs.get(f"refs/heads/{ref}")
        tag = refs.get(f"refs/tags/{ref}")
        if bool(branch) == bool(tag):
            raise ValueError("Git ref is missing or ambiguous")
        commit = branch or refs.get(f"refs/tags/{ref}^{{}}") or tag
    if not commit or not _COMMIT.fullmatch(commit):
        raise ValueError("Git source has no resolvable commit")
    return commit


def _hash_files(root: Path, capture: Path | None = None) -> tuple[str, BinaryIO | None]:
    root = Path(root).resolve()
    capture = Path(capture).resolve() if capture is not None else None
    if capture is not None and not capture.is_relative_to(root):
        raise ValueError("Asset is outside plugin folder")
    captured = None
    digest = hashlib.sha256()
    try:
        for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            relative = path.relative_to(root).as_posix().encode("utf-8")
            if path.is_symlink():
                entry_type = b"l"
                content = os.readlink(path).encode("utf-8")
            elif path.is_dir():
                entry_type = b"d"
                content = b""
            elif path.is_file():
                entry_type = b"x" if path.stat().st_mode & 0o111 else b"f"
                size = path.stat().st_size
                digest.update(entry_type)
                digest.update(len(relative).to_bytes(8, "big"))
                digest.update(relative)
                digest.update(size.to_bytes(8, "big"))
                target = None
                if path == capture:
                    captured = tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
                    target = captured
                read_size = 0
                with path.open("rb") as stream:
                    while chunk := stream.read(64 * 1024):
                        read_size += len(chunk)
                        digest.update(chunk)
                        if target is not None:
                            target.write(chunk)
                if read_size != size:
                    raise ValueError("Plugin file changed while hashing")
                continue
            else:
                raise ValueError("Unsupported file type in plugin")
            digest.update(entry_type)
            digest.update(len(relative).to_bytes(8, "big"))
            digest.update(relative)
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
        if captured is not None:
            captured.seek(0)
        return digest.hexdigest(), captured
    except BaseException:
        if captured is not None:
            captured.close()
        raise


def files_sha256(root: Path) -> str:
    """Hash relative paths, entry types, executable bits, and file contents."""
    return _hash_files(root)[0]


def files_sha256_with_asset(root: Path, asset: Path) -> tuple[str, bytes]:
    """Return the package hash and the exact asset bytes included in that hash."""
    digest, captured = files_sha256_with_asset_snapshot(root, asset)
    try:
        return digest, captured.read()
    finally:
        captured.close()


def files_sha256_with_asset_snapshot(root: Path, asset: Path) -> tuple[str, BinaryIO]:
    """Return the package hash and a spooled snapshot of the exact asset bytes."""
    digest, captured = _hash_files(root, Path(asset))
    if captured is None:
        raise ValueError("Asset is not a regular file in plugin folder")
    return digest, captured


def stage_git_source(source: str, stage: Path, kollab_version: str) -> dict:
    """Stage a checked Git commit without exposing its Git metadata to plugins."""
    url, ref = parse_git_source(source)
    commit = resolve_git_commit(url, ref)
    stage = Path(stage)
    stage.parent.mkdir(parents=True, exist_ok=True)
    stage.mkdir()
    try:
        with tempfile.TemporaryDirectory(prefix=".plugin-clone-", dir=stage.parent) as temporary:
            clone = Path(temporary) / "repo"
            _git("clone", "--no-checkout", "--", url, str(clone))
            with tempfile.SpooledTemporaryFile(
                max_size=_PLUGIN_ARCHIVE_MEMORY_BYTES, mode="w+b"
            ) as archive:
                _write_bounded_git_archive(clone, commit, archive)
                _check_git_archive_file_count(archive)
                archive.seek(0)
                with tarfile.open(fileobj=archive, mode="r:") as tar:
                    tar.extractall(stage, filter="data")
        manifest = validate_manifest(stage, kollab_version)
        return {
            "source": url,
            "ref": ref,
            "commit": commit,
            "files_sha256": files_sha256(stage),
            "manifest": manifest,
        }
    except BaseException:
        shutil.rmtree(stage)
        raise


def verify_stage(stage: Path, staged: dict, commit: str, digest: str) -> None:
    """Refuse confirmation if the pinned revision or any staged file changed."""
    if not _COMMIT.fullmatch(commit) or commit != staged.get("commit"):
        raise ValueError("Plugin commit changed")
    if digest != staged.get("files_sha256") or files_sha256(stage) != digest:
        raise ValueError("Plugin files changed after staging")


def _read_registry(path: Path) -> dict:
    if not path.exists():
        return {"plugins": {}, "dev": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read plugin registry") from exc
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), dict) or not isinstance(data.get("dev"), dict):
        raise ValueError("Invalid plugin registry")
    return data


_MAX_ENABLE_ORDER = (1 << 53) - 1  # Exactly representable in the browser's Number type.


def _set_enable_order(registry: dict, plugin_id: str, enabled: bool, *, was_enabled: bool = False) -> None:
    """Update durable command priority while holding the plugin registry lock.

    A registry written before ranks existed has enabled plugins with none; they are ranked first, in
    file order (the order they loaded in), so giving one plugin a rank cannot move it ahead of the
    others. `was_enabled` says `plugin_id` was already on, so it keeps its file-order place too.
    """
    current = registry.get("enable_order", {})
    counter = registry.get("enable_counter", 0)
    if not isinstance(current, dict) or type(counter) is not int or not 0 <= counter <= _MAX_ENABLE_ORDER:
        raise ValueError("Invalid plugin enable order")
    if any(
        not isinstance(key, str) or type(value) is not int or not 0 < value <= _MAX_ENABLE_ORDER
        for key, value in current.items()
    ):
        raise ValueError("Invalid plugin enable order")
    order = dict(current)
    if enabled:
        counter = max(counter, *order.values(), 0)
        plugins = registry.get("plugins", {})
        unranked = [
            key for key, record in (plugins.items() if isinstance(plugins, dict) else ())
            if isinstance(record, dict) and record.get("enabled") is True and key not in order
        ]
        dev = registry.get("dev", {})
        unranked += [f"{key}@dev" for key in (dev if isinstance(dev, dict) else ()) if f"{key}@dev" not in order]
        for key in unranked:
            if key == plugin_id and not was_enabled:
                continue
            counter += 1
            order[key] = counter
        if plugin_id not in order or not was_enabled:
            counter += 1
            order[plugin_id] = counter
        if counter > _MAX_ENABLE_ORDER:
            raise ValueError("Plugin enable order exhausted")
    else:
        order.pop(plugin_id, None)
    registry["enable_order"] = order
    registry["enable_counter"] = counter


def _write_json(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _recover_locked(home: Path) -> None:
    plugins_dir = home / "plugins"
    registry_path = home / "plugins.json"
    for journal in sorted(plugins_dir.glob(".*.transaction.json")):
        try:
            transaction = json.loads(journal.read_text(encoding="utf-8"))
            plugin_id = transaction["id"]
            if (
                not isinstance(plugin_id, str)
                or not _ID.fullmatch(plugin_id)
                or journal.name != f".{plugin_id}.transaction.json"
            ):
                raise ValueError("Invalid transaction id")
            previous = transaction["registry"]
            if (
                not isinstance(previous, dict)
                or not isinstance(previous.get("plugins"), dict)
                or not isinstance(previous.get("dev"), dict)
            ):
                raise ValueError("Invalid transaction registry")
            live = plugins_dir / plugin_id
            old = plugins_dir / f"{plugin_id}.old"
            if transaction.get("committed") is True:
                if old.exists():
                    shutil.rmtree(old)
            else:
                if old.exists():
                    if live.exists():
                        shutil.rmtree(live)
                    os.replace(old, live)
                elif plugin_id not in previous["plugins"] and live.exists():
                    shutil.rmtree(live)
                if _read_registry(registry_path) != previous:
                    _write_json(registry_path, previous)
            journal.unlink()
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot recover plugin transaction {journal.name}") from exc


def recover_installs() -> None:
    """Finish or roll back interrupted swaps before reading the registry."""
    home = Path.home() / ".kollab"
    (home / "plugins").mkdir(parents=True, exist_ok=True)
    with locked_file(home / "plugins.json.lock", private=True):
        _recover_locked(home)


EXPECT_ABSENT = object()


def install_stage(stage: Path, staged: dict, commit: str, digest: str, *, expected_record: object = None) -> None:
    """Atomically swap a confirmed staged package into the user's plugin store."""
    plugin_id = staged.get("manifest", {}).get("id")
    if not isinstance(plugin_id, str) or not _ID.fullmatch(plugin_id):
        raise ValueError("Invalid plugin id")
    from .registry import _bundled_plugin_packages

    if any(manifest.get("id") == plugin_id for _, manifest in _bundled_plugin_packages()):
        raise ValueError(f"Plugin ID '{plugin_id}' is reserved by a bundled built-in")
    home = Path.home() / ".kollab"
    plugins_dir = home / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    registry_path = home / "plugins.json"
    live = plugins_dir / plugin_id
    old = plugins_dir / f"{plugin_id}.old"
    journal = plugins_dir / f".{plugin_id}.transaction.json"
    with locked_file(home / "plugins.json.lock", private=True):
        _recover_locked(home)
        verify_stage(stage, staged, commit, digest)
        registry = _read_registry(registry_path)
        prior = registry["plugins"].get(plugin_id)
        if expected_record is EXPECT_ABSENT:
            if prior is not None:
                raise ValueError("Plugin already installed; use update")
        elif expected_record is not None and prior != expected_record:
            raise ValueError("Plugin registry changed during approval; try again")
        if live.exists() != (prior is not None) or old.exists():
            raise ValueError("Plugin folder and registry disagree")
        transaction = {"id": plugin_id, "registry": registry, "committed": False}
        _write_json(journal, transaction)
        try:
            if live.exists():
                os.replace(live, old)
            os.replace(stage, live)
            now = datetime.now(timezone.utc).isoformat()
            record = {
                "source": staged["source"],
                "ref": staged["ref"],
                "commit": commit,
                "files_sha256": digest,
                "enabled": prior.get("enabled", True) if prior else True,
                "enabled_path": prior.get("enabled_path", os.environ.get("PATH", os.defpath))
                if prior
                else os.environ.get("PATH", os.defpath),
                "granted": staged["manifest"].get("uses", []),
                "added": prior.get("added", now) if prior else now,
                "updated": now,
            }
            next_registry = {**registry, "plugins": {**registry["plugins"], plugin_id: record}}
            order = registry.get("enable_order")
            has_order = isinstance(order, dict) and plugin_id in order
            # A registry from before enable_order existed has enabled plugins with no order.
            if record["enabled"] and (not isinstance(prior, dict) or not prior.get("enabled") or not has_order):
                _set_enable_order(
                    next_registry, plugin_id, True, was_enabled=isinstance(prior, dict) and prior.get("enabled") is True
                )
            _write_json(registry_path, next_registry)
            transaction["committed"] = True
            _write_json(journal, transaction)
            _recover_locked(home)
        except BaseException:
            # Leave the journal if recovery itself fails; next startup retries.
            try:
                _recover_locked(home)
            except Exception as exc:
                logger.warning(
                    "Plugin installation rollback failed; recovery will retry: %s",
                    redact_sensitive_text(str(exc)),
                )
            raise


def remove_package(plugin_id: str, *, expected_record: dict, purge: bool = False) -> None:
    """Remove an approved package, optionally purging data under the registry lock."""
    if not isinstance(plugin_id, str) or not _ID.fullmatch(plugin_id):
        raise ValueError("Invalid plugin id")
    home = Path.home() / ".kollab"
    plugins_dir = home / "plugins"
    registry_path = home / "plugins.json"
    live = plugins_dir / plugin_id
    old = plugins_dir / f"{plugin_id}.old"
    journal = plugins_dir / f".{plugin_id}.transaction.json"
    with locked_file(home / "plugins.json.lock", private=True):
        _recover_locked(home)
        registry = _read_registry(registry_path)
        prior = registry["plugins"].get(plugin_id)
        if prior != expected_record:
            raise ValueError("Plugin registry changed during approval; try again")
        if not isinstance(prior, dict):
            raise ValueError("Plugin is not installed")
        if live.is_symlink() or not live.is_dir() or old.exists() or old.is_symlink():
            raise ValueError("Plugin folder and registry disagree")
        transaction = {"id": plugin_id, "registry": registry, "committed": False}
        _write_json(journal, transaction)
        try:
            os.replace(live, old)
            next_plugins = dict(registry["plugins"])
            del next_plugins[plugin_id]
            next_registry = {**registry, "plugins": next_plugins}
            _set_enable_order(next_registry, plugin_id, False)
            _write_json(registry_path, next_registry)
            transaction["committed"] = True
            _write_json(journal, transaction)
            _recover_locked(home)
        except Exception:
            _recover_locked(home)
            raise
        if purge:
            data = home / "plugin-data" / plugin_id
            if data.is_symlink() or (home / "plugin-data").is_symlink():
                raise ValueError("Plugin removed, but data path changed; data was not purged")
            if data.exists():
                shutil.rmtree(data)
