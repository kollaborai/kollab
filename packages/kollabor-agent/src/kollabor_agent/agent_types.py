"""Persistent, versioned storage for reusable agent types (#2050)."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kollabor_config.config_utils import get_bundled_agents_dir, resolve_global_path
from kollabor_config.file_lock import locked_file

_IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FRONTMATTER_TITLE = re.compile(r"^title\s*:", re.MULTILINE)
_MAX_SECTIONS = 100
_MAX_TEXT_BYTES = 64 * 1024
_RETAINED_VERSIONS = 20
# A new type allows every tool until its tools list is narrowed (#2050).
DEFAULT_TOOLS = ("*",)
# Bundled agent folders that are not agent roles (same skip list as AgentManager).
_BUNDLED_SKIP_DIRS = {"__pycache__", ".git", ".svn", "node_modules", "_shared", "_base", "system"}


def _below(root: Path, name: str) -> Path:
    """``<root>/<name>``, refused unless it is exactly one level below ``root``.

    Slugs, section ids and providers are already validated; this lexical check is the second guard
    (and the one CodeQL's path-injection query recognizes). Symlink checks run on the returned path.
    """
    base = os.path.join(os.path.abspath(root), "")
    path = os.path.abspath(os.path.join(base, name))
    if not path.startswith(base) or os.path.dirname(path) != base[:-1]:
        raise ValueError(f"invalid agent type path name: {name!r}")
    return Path(path)


class AgentTypeConflictError(ValueError):
    """The requested base version is no longer current."""


class AgentTypeValidationError(ValueError):
    """An editable type payload violates the storage contract."""


class AgentTypeStore:
    """Read and publish immutable agent type snapshots under ``~/.kollab``."""

    def __init__(self, root: Path | None = None, bundled_root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else resolve_global_path("agent-types")
        self.bundled_root: Path | None = (
            Path(bundled_root) if bundled_root is not None else get_bundled_agents_dir()
        )

    @staticmethod
    def valid_identifier(value: Any) -> bool:
        return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None

    @staticmethod
    def slugify(name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        slug = slug[:64].rstrip("-")
        if not slug or not slug[0].isalnum():
            raise ValueError("name must produce a valid slug")
        return slug

    def _type_dir(self, slug: str, *, must_exist: bool = True) -> Path:
        if not self.valid_identifier(slug):
            raise ValueError("invalid agent type slug")
        if self.root.is_symlink():
            raise ValueError("agent type root cannot be a symlink")
        path = _below(self.root, slug)
        if path.is_symlink():
            raise ValueError("agent type path cannot be a symlink")
        resolved_root = self.root.resolve()
        resolved = path.resolve(strict=False)
        if resolved.parent != resolved_root:
            raise ValueError("agent type path escapes storage root")
        if must_exist and not path.is_dir():
            raise FileNotFoundError(f"agent type not found: {slug}")
        return path

    def _builtin_type(self, slug: str) -> dict[str, Any] | None:
        """Read a bundled agent role as a built-in type (#2972).

        Bundled roles stay the source of truth: the store overlays ``~/.kollab/agent-types``
        on top of them, so a later bundled prompt update is picked up until a user saves an
        override for that slug.
        """
        root = self.bundled_root
        if root is None or not self.valid_identifier(slug) or slug in _BUNDLED_SKIP_DIRS:
            return None
        folder = root / slug
        if folder.is_symlink() or not folder.is_dir():
            return None
        prompt = folder / "system_prompt.md"
        if prompt.is_symlink() or not prompt.is_file():
            return None
        metadata: dict[str, Any] = {}
        meta_path = folder / "agent.json"
        if meta_path.is_file() and not meta_path.is_symlink():
            try:
                parsed = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                parsed = {}
            if isinstance(parsed, dict):
                metadata = parsed
        name = metadata.get("display_name")
        if not isinstance(name, str) or not name.strip():
            name = slug
        description = metadata.get("description")
        if not isinstance(description, str):
            description = ""
        tools = metadata.get("tools")
        if not isinstance(tools, list) or not all(isinstance(item, str) for item in tools):
            tools = list(DEFAULT_TOOLS)
        skills = metadata.get("skills")
        if not isinstance(skills, list) or not all(isinstance(item, str) for item in skills):
            skills = []
        try:
            updated_at = datetime.fromtimestamp(prompt.stat().st_mtime, timezone.utc).isoformat()
        except OSError:
            updated_at = ""
        return {
            "slug": slug,
            "name": name.strip(),
            "description": description,
            "version": 1,
            "updated_at": updated_at,
            "section_order": [],
            "enabled_sections": [],
            "tools": tools,
            "skills": skills,
            "sections": [],
        }

    def _builtin_slugs(self) -> list[str]:
        root = self.bundled_root
        if root is None or root.is_symlink() or not root.is_dir():
            return []
        slugs = []
        for path in root.iterdir():
            if path.name in _BUNDLED_SKIP_DIRS or path.name.startswith("."):
                continue
            if not self.valid_identifier(path.name):
                continue
            if path.is_symlink() or not path.is_dir():
                continue
            if (path / "system_prompt.md").is_file():
                slugs.append(path.name)
        return sorted(slugs)

    def lock_path(self, slug: str) -> Path | None:
        """The lock file for a user type, or None when only a bundled role has the slug.

        Raises FileNotFoundError when neither a user type nor a bundled role exists.
        """
        folder = self._type_dir(slug, must_exist=False)
        if folder.is_dir():
            return folder / ".lock"
        if self._builtin_type(slug) is None:
            raise FileNotFoundError(f"agent type not found: {slug}")
        return None

    def _materialize(self, slug: str) -> None:
        """Copy a bundled role into the user store as version 1 so an edit can overlay it."""
        builtin = self._builtin_type(slug)
        if builtin is None:
            raise FileNotFoundError(f"agent type not found: {slug}")
        self.root.mkdir(parents=True, exist_ok=True)
        with locked_file(self.root / ".lock", "a+", private=True):
            folder = self._type_dir(slug, must_exist=False)
            if folder.is_dir():
                return
            folder.mkdir()
            try:
                with locked_file(folder / ".lock", "a+", private=True):
                    self._write_snapshot(
                        folder,
                        1,
                        {
                            key: builtin[key]
                            for key in (
                                "name",
                                "description",
                                "section_order",
                                "enabled_sections",
                                "tools",
                                "skills",
                                "sections",
                            )
                        },
                    )
                    self._publish(folder, 1)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def _normalize(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise AgentTypeValidationError("agent type must be an object")
        name, description = data.get("name"), data.get("description")
        if not isinstance(name, str) or not name.strip():
            raise AgentTypeValidationError("name must be a non-empty string")
        if not isinstance(description, str):
            raise AgentTypeValidationError("description must be a string")
        order = data.get("section_order")
        enabled = data.get("enabled_sections")
        sections = data.get("sections")
        if not isinstance(order, list) or not all(self.valid_identifier(x) for x in order):
            raise AgentTypeValidationError("section_order must contain valid section IDs")
        if not isinstance(enabled, list) or not all(self.valid_identifier(x) for x in enabled):
            raise AgentTypeValidationError("enabled_sections must contain valid section IDs")
        if not isinstance(sections, list) or len(sections) > _MAX_SECTIONS:
            raise AgentTypeValidationError("sections must contain at most 100 sections")
        if not isinstance(data.get("tools", []), list) or not all(isinstance(x, str) for x in data.get("tools", [])):
            raise AgentTypeValidationError("tools must be a list of strings")
        if not isinstance(data.get("skills", []), list) or not all(isinstance(x, str) for x in data.get("skills", [])):
            raise AgentTypeValidationError("skills must be a list of strings")
        found: dict[str, dict[str, Any]] = {}
        for section in sections:
            if not isinstance(section, dict):
                raise AgentTypeValidationError("section must be an object")
            section_id, title, text = section.get("id"), section.get("title"), section.get("text")
            if not self.valid_identifier(section_id) or section_id in found:
                raise AgentTypeValidationError("section IDs must be valid and unique")
            if not isinstance(title, str) or not isinstance(text, str):
                raise AgentTypeValidationError("section title and text must be strings")
            if len(text.encode("utf-8")) > _MAX_TEXT_BYTES:
                raise AgentTypeValidationError("section text exceeds 64 KiB")
            variants = section.get("provider_variants", [])
            if not isinstance(variants, list):
                raise AgentTypeValidationError("provider_variants must be a list")
            variant_map: dict[str, str] = {}
            for variant in variants:
                if not isinstance(variant, dict):
                    raise AgentTypeValidationError("provider variant must be an object")
                provider, variant_text = variant.get("provider"), variant.get("text")
                if not self.valid_identifier(provider) or provider in variant_map:
                    raise AgentTypeValidationError("provider names must be valid and unique")
                if not isinstance(variant_text, str) or len(variant_text.encode("utf-8")) > _MAX_TEXT_BYTES:
                    raise AgentTypeValidationError("provider variant text must be a string no larger than 64 KiB")
                variant_map[provider] = variant_text
            found[section_id] = {
                "id": section_id,
                "title": title,
                "text": text,
                "provider_variants": variant_map,
            }
        if len(order) != len(found) or len(set(order)) != len(order) or set(order) != set(found):
            raise AgentTypeValidationError("section_order must contain every section ID exactly once")
        if len(set(enabled)) != len(enabled) or not set(enabled).issubset(found):
            raise AgentTypeValidationError("enabled_sections must refer to unique section IDs")
        return {
            "name": name.strip(),
            "description": description,
            "section_order": order,
            "enabled_sections": enabled,
            "tools": data.get("tools", list(DEFAULT_TOOLS)),
            "skills": data.get("skills", []),
            "sections": [found[key] for key in order],
        }

    @staticmethod
    def _section_text(title: str, text: str) -> str:
        return f"---\ntitle: {json.dumps(title, ensure_ascii=False)}\n---\n{text}"

    def _write_snapshot(self, folder: Path, version: int, data: dict[str, Any]) -> None:
        normalized = self._normalize(data)
        versions = folder / "versions"
        versions.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{version}.", dir=versions))
        try:
            stamp = datetime.now(timezone.utc).isoformat()
            metadata = {
                key: normalized[key]
                for key in ("name", "description", "section_order", "enabled_sections", "tools", "skills")
            }
            metadata.update(version=version, updated_at=stamp)
            (staging / "sections").mkdir()
            self._write_file(
                staging / "type.json", (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode()
            )
            for section in normalized["sections"]:
                section_dir = staging / "sections"
                self._write_file(
                    _below(section_dir, f"{section['id']}.md"),
                    self._section_text(section["title"], section["text"]).encode("utf-8"),
                )
                for provider, text in section["provider_variants"].items():
                    self._write_file(
                        _below(section_dir, f"{section['id']}@{provider}.md"),
                        self._section_text(section["title"], text).encode("utf-8"),
                    )
            self._fsync_dir(staging / "sections")
            self._fsync_dir(staging)
            destination = versions / str(version)
            os.replace(staging, destination)
            self._fsync_dir(versions)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    @staticmethod
    def _write_file(path: Path, contents: bytes) -> None:
        with path.open("xb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())

    def _publish(self, folder: Path, version: int) -> None:
        temp = folder / f".current.{os.getpid()}.{next(tempfile._get_candidate_names())}"
        try:
            self._write_file(temp, f"{version}\n".encode())
            os.replace(temp, folder / "current")
            self._fsync_dir(folder)
        finally:
            temp.unlink(missing_ok=True)

    def create(self, name: str, description: str = "", **fields: Any) -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-empty string")
        self.root.mkdir(parents=True, exist_ok=True)
        with locked_file(self.root / ".lock", "a+", private=True):
            base = self.slugify(name)
            slug = base
            suffix = 2
            while _below(self.root, slug).exists() or self._builtin_type(slug) is not None:
                slug = f"{base[: max(1, 64 - len(str(suffix)) - 1)]}-{suffix}"
                suffix += 1
            folder = self._type_dir(slug, must_exist=False)
            folder.mkdir()
            try:
                with locked_file(folder / ".lock", "a+", private=True):
                    data = {"name": name, "description": description, **fields}
                    self._write_snapshot(folder, 1, data)
                    self._publish(folder, 1)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
        return self.get(slug)

    def resolve_current(self, slug: str) -> int:
        folder = self._type_dir(slug)
        current = folder / "current"
        if current.is_symlink():
            raise ValueError("current pointer cannot be a symlink")
        try:
            value = current.read_text(encoding="ascii").strip()
            version = int(value)
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError("invalid current pointer") from exc
        if version < 1:
            raise ValueError("invalid current pointer")
        return version

    def read_version(self, slug: str, version: int) -> dict[str, Any]:
        folder = self._type_dir(slug)
        if not isinstance(version, int) or version < 1:
            raise ValueError("invalid version")
        snapshot = _below(folder / "versions", str(version))
        if (folder / "versions").is_symlink():
            raise ValueError("versions directory cannot be a symlink")
        if snapshot.is_symlink() or not snapshot.is_dir():
            raise FileNotFoundError(f"agent type version not found: {version}")
        metadata_path = snapshot / "type.json"
        if metadata_path.is_symlink():
            raise ValueError("type metadata cannot be a symlink")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("could not read agent type metadata") from exc
        if not isinstance(metadata, dict) or metadata.get("version") != version:
            raise ValueError("invalid agent type metadata")
        section_dir = snapshot / "sections"
        if section_dir.is_symlink() or not section_dir.is_dir():
            raise ValueError("invalid section directory")
        sections: list[dict[str, Any]] = []
        order = metadata.get("section_order")
        if not isinstance(order, list) or not all(self.valid_identifier(item) for item in order):
            raise ValueError("invalid section order")
        for section_id in order:
            base_path = section_dir / f"{section_id}.md"
            title, text = self._read_section(base_path)
            variants = []
            for candidate in sorted(section_dir.glob(f"{section_id}@*.md")):
                if candidate.is_symlink():
                    raise ValueError("provider section cannot be a symlink")
                provider = candidate.name[len(section_id) + 1 : -3]
                if not self.valid_identifier(provider):
                    raise ValueError("invalid provider section")
                _variant_title, variant_text = self._read_section(candidate)
                variants.append({"provider": provider, "text": variant_text})
            sections.append({"id": section_id, "title": title, "text": text, "provider_variants": variants})
        return {
            "slug": slug,
            **{
                key: metadata[key]
                for key in (
                    "name",
                    "description",
                    "version",
                    "updated_at",
                    "section_order",
                    "enabled_sections",
                    "tools",
                    "skills",
                )
            },
            "sections": sections,
        }

    @staticmethod
    def _read_section(path: Path) -> tuple[str, str]:
        if path.is_symlink() or not path.is_file():
            raise ValueError("required section file missing or unsafe")
        try:
            contents = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValueError("could not read section file") from exc
        lines = contents.splitlines(keepends=True)
        if not lines or lines[0].rstrip("\r\n") != "---":
            raise ValueError("invalid section front matter")
        closing = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n") == "---"), None)
        if closing is None:
            raise ValueError("invalid section front matter")
        front = "".join(lines[1:closing])
        titles = _FRONTMATTER_TITLE.findall(front)
        if len(titles) != 1:
            raise ValueError("section front matter must have one title")
        try:
            import yaml

            parsed = yaml.safe_load(front)
        except Exception as exc:
            raise ValueError("invalid section front matter") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("title"), str):
            raise ValueError("section title must be a string")
        body = "".join(lines[closing + 1 :])
        return parsed["title"], body

    def get(self, slug: str) -> dict[str, Any]:
        folder = self._type_dir(slug, must_exist=False)
        if not folder.is_dir():
            builtin = self._builtin_type(slug)
            if builtin is None:
                raise FileNotFoundError(f"agent type not found: {slug}")
            return builtin
        version = self.resolve_current(slug)
        return self.read_version(slug, version)

    def save(self, slug: str, payload: dict[str, Any]) -> dict[str, Any]:
        folder = self._type_dir(slug, must_exist=False)
        if not isinstance(payload, dict):
            raise AgentTypeValidationError("payload must be an object")
        required = ("name", "description", "section_order", "enabled_sections", "tools", "skills", "sections")
        missing = [key for key in required if key not in payload]
        if missing:
            raise AgentTypeValidationError(f"missing required fields: {', '.join(missing)}")
        base_version = payload.get("base_version")
        editable = {key: payload[key] for key in required}
        if not isinstance(base_version, int) or isinstance(base_version, bool) or base_version < 1:
            raise AgentTypeValidationError("base_version must be a positive integer")
        if not folder.is_dir():
            # Editing a built-in type copies the bundled role as version 1 first (#2972).
            builtin = self._builtin_type(slug)
            if builtin is None:
                raise FileNotFoundError(f"agent type not found: {slug}")
            if base_version != builtin["version"]:
                raise AgentTypeConflictError("base_version does not match current version")
            self._materialize(slug)
            folder = self._type_dir(slug)
        with locked_file(folder / ".lock", "a+", private=True):
            current = self.resolve_current(slug)
            if base_version != current:
                raise AgentTypeConflictError("base_version does not match current version")
            self._remove_unpublished_versions(folder, current)
            self._write_snapshot(folder, current + 1, editable)
            try:
                self._publish(folder, current + 1)
            except BaseException:
                shutil.rmtree(folder / "versions" / str(current + 1), ignore_errors=True)
                raise
            self._prune(folder, current + 1)
        return self.get(slug)

    @staticmethod
    def _remove_unpublished_versions(folder: Path, current: int) -> None:
        versions = folder / "versions"
        if versions.is_symlink() or not versions.is_dir():
            raise ValueError("invalid versions directory")
        for path in versions.iterdir():
            if path.name.isdigit() and int(path.name) > current and not path.is_symlink() and path.is_dir():
                shutil.rmtree(path)

    def _prune(self, folder: Path, latest: int) -> None:
        versions = folder / "versions"
        for path in versions.iterdir():
            if path.name.isdigit() and int(path.name) <= latest - _RETAINED_VERSIONS and not path.is_symlink():
                shutil.rmtree(path)
        self._fsync_dir(versions)

    def versions(self, slug: str) -> list[dict[str, Any]]:
        folder = self._type_dir(slug, must_exist=False)
        if not folder.is_dir():
            builtin = self._builtin_type(slug)
            if builtin is None:
                raise FileNotFoundError(f"agent type not found: {slug}")
            return [{"version": builtin["version"], "updated_at": builtin["updated_at"]}]
        current = self.resolve_current(slug)
        versions_dir = folder / "versions"
        if versions_dir.is_symlink() or not versions_dir.is_dir():
            raise ValueError("invalid versions directory")
        result = []
        for path in sorted(
            (x for x in versions_dir.iterdir() if x.name.isdigit() and int(x.name) <= current),
            key=lambda x: int(x.name),
            reverse=True,
        ):
            data = self.read_version(slug, int(path.name))
            result.append({"version": data["version"], "updated_at": data["updated_at"]})
        return result

    def restore(self, slug: str, version: int, base_version: int) -> dict[str, Any]:
        folder = self._type_dir(slug, must_exist=False)
        if not folder.is_dir():
            builtin = self._builtin_type(slug)
            if builtin is None:
                raise FileNotFoundError(f"agent type not found: {slug}")
            if base_version != builtin["version"]:
                raise AgentTypeConflictError("base_version does not match current version")
            self._materialize(slug)
            folder = self._type_dir(slug)
        with locked_file(folder / ".lock", "a+", private=True):
            current = self.resolve_current(slug)
            if base_version != current:
                raise AgentTypeConflictError("base_version does not match current version")
            if version > current:
                raise FileNotFoundError(f"agent type version not found: {version}")
            old = self.read_version(slug, version)
            self._remove_unpublished_versions(folder, current)
            self._write_snapshot(
                folder,
                current + 1,
                {
                    key: old[key]
                    for key in (
                        "name",
                        "description",
                        "section_order",
                        "enabled_sections",
                        "tools",
                        "skills",
                        "sections",
                    )
                },
            )
            try:
                self._publish(folder, current + 1)
            except BaseException:
                shutil.rmtree(folder / "versions" / str(current + 1), ignore_errors=True)
                raise
            self._prune(folder, current + 1)
        return self.get(slug)

    def list(self) -> list[dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        if self.root.exists():
            if self.root.is_symlink() or not self.root.is_dir():
                raise ValueError("invalid agent type root")
            for path in sorted(self.root.iterdir(), key=lambda item: item.name):
                if path.name.startswith("."):
                    continue
                if path.is_symlink():
                    raise ValueError("agent type folder cannot be a symlink")
                if path.is_dir():
                    result[path.name] = self.get(path.name)
        for slug in self._builtin_slugs():
            if slug not in result:
                builtin = self._builtin_type(slug)
                if builtin is not None:
                    result[slug] = builtin
        return [result[slug] for slug in sorted(result)]
