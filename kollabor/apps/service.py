"""Apps: the directory of MCP servers, CLI tools and skills, and what Add does.

Row state comes from the catalog, the MCP settings file, PATH and the skill
library. MCP writes go through MCPManager, CLI installs run a catalog argv
(never a shell), and skill archives come from codeload.github.com only.
"""

import asyncio
import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Awaitable, BinaryIO, Callable, Iterator

from kollabor_agent import MCPManager
from kollabor_agent.agent_manager import Skill
from kollabor_agent.mcp_config_redaction import redact_url
from kollabor_agent.mcp_config_store import run_mcp_mutation
from kollabor_agent.mcp_url_secret import redact_stored_query
from kollabor_config.config_utils import (
    get_bundled_skills_dir,
    get_local_config_directory,
)

from . import registry
from .catalog import TOKEN_RE, load_catalog

logger = logging.getLogger(__name__)

CLI_TIMEOUT_SECONDS = 600  # ponytail: blocking install; background job + polling if installs get slow
# ponytail: a skill costs its whole repo's tarball (OfficeCLI 74 MB, HyperFrames 124 MB);
# fetch just the folder through the GitHub trees API if big skill repos become common.
DOWNLOAD_MAX_BYTES = 300 * 1024 * 1024  # the whole repo tarball, streamed, not the skill
SKILL_MAX_BYTES = 5 * 1024 * 1024
OUTPUT_TAIL_CHARS = 2000
APP_MARKER = ".kollab-app.json"
MCP_MARKER = "added_by"  # servers.<id>.added_by == "apps": Apps wrote it, so Apps may remove it
KIND_BADGE = {"mcp": "MCP", "cli": "CLI", "skill": "Skill", "mascot": "Mascot"}
KIND_TITLES = (("mcp", "MCP Servers"), ("cli", "CLI Tools"), ("skill", "Skills"))
COMES_WITH = {"npm": "node", "npx": "node", "uvx": "uv"}  # a program that is part of another one
PROGRAM_NAMES = {"brew": "Homebrew", "docker": "Docker", "node": "Node.js"}  # the catalog names its own tools
# Programs whose makers have an installer for every system.
DOWNLOADS = {"docker": "https://docs.docker.com/get-docker/", "node": "https://nodejs.org/en/download"}
_installs: dict[str, asyncio.Lock] = {}  # ponytail: per process; two agents that install one program at once can clash


def _result(ok: bool, message: str, mcp_changed: bool = False, skills_changed: bool = False) -> dict[str, Any]:
    return {"ok": ok, "message": message, "mcp_changed": mcp_changed, "skills_changed": skills_changed}


def _mcp_preview(mcp: dict[str, Any]) -> str:
    if mcp.get("type") == "http":
        return redact_url(str(redact_stored_query(mcp).get("url") or ""))[0]
    command = str(mcp.get("command") or "")
    return shlex.join([command, *map(str, mcp.get("args", []))]) if command else ""


def _installed(app: dict[str, Any]) -> dict[str, Any]:
    after = app["cli"].get("post_install")
    return _result(True, f"Installed {app['name']}." + (f" Next, run `{after}` in your terminal." if after else ""))


_MASCOT_SLUG_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")  # the catalog's ID part rule


def _bundled_mascot_examples() -> Path | None:
    """bundles/mascots/examples/, in the repo tree or the installed wheel."""
    from kollabor_config import config_utils

    bundled = config_utils._get_bundled_dir("mascots")
    return bundled / "examples" if bundled is not None else None


def _mascot_assets(manifest: dict[str, Any]) -> list[str]:
    """The asset files a manifest names: its poster and its model, the two the engine validator reads."""
    visual = manifest.get("visual")
    names = [manifest.get("poster"), visual.get("model") if isinstance(visual, dict) else None]
    return [name for name in names if isinstance(name, str)]


MASCOT_STARTERS = ("hamburger-hat", "puddle", "clay-walker")


def read_mascot_package(folder: Path) -> list[tuple[str, Path, dict[str, Any]]]:
    """(library folder, manifest path, manifest) for each character and part manifest in a package folder."""
    package = []
    for path in sorted(folder.glob("*.json")):
        if path.name in ("package.json", "package-lock.json"):
            continue  # npm metadata, not a mascot manifest
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ValueError(f"{path.name}: invalid_json at manifest ({exc})") from exc
        if not isinstance(manifest, dict) or manifest.get("kind") not in ("character", "part"):
            raise ValueError(f"{path.name}: invalid_kind at kind")
        package.append(("characters" if manifest["kind"] == "character" else "parts", path, manifest))
    return package


def _mascot_ids_elsewhere(package: list[tuple[str, Path, dict[str, Any]]], mascots_dir: Path) -> dict[str, str]:
    """IDs that library manifests other than this package's own files already use, each with its file."""
    own = {(folder, path.name) for folder, path, _ in package}
    taken: dict[str, str] = {}
    for folder in ("characters", "parts"):
        directory = mascots_dir / folder
        if not directory.is_dir():
            continue
        for path in directory.glob("*.json"):
            if (folder, path.name) in own:
                continue
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(manifest, dict) and isinstance(manifest.get("id"), str):
                taken.setdefault(manifest["id"], f"{folder}/{path.name}")
    return taken


def _same_file(installed: Path, shipped: Path) -> bool | None:
    """True for the same bytes, None when either file is missing, False otherwise (unreadable counts as changed)."""
    try:
        return installed.read_bytes() == shipped.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return False


def _mascot_ledger(mascots_dir: Path) -> Path:
    # The exact files Apps placed, beside the library so the engine never reads it: Apps repairs and removes only these.
    return mascots_dir.with_name("mascots-from-apps.json")


def _file_identity(path: Path) -> list[int] | None:
    # ponytail: inode and mtime, so a copy by hand gets a new pair; a copy keeping mtime on a reused inode would pass.
    try:
        stat = path.stat()
    except OSError:
        return None
    return [stat.st_ino, stat.st_mtime_ns]


def _mascot_files(package: list[tuple[str, Path, dict[str, Any]]]) -> list[str]:
    """Library-relative paths of a package's manifests and assets."""
    manifests = [f"{folder}/{path.name}" for folder, path, _ in package]
    return manifests + [f"assets/{m['id']}/{name}" for _, _, m in package for name in _mascot_assets(m)]


def mascots_from_apps(mascots_dir: Path) -> dict[str, list[int]]:
    """Library-relative path to the identity of each file Apps placed; an unreadable record means none."""
    try:
        files = json.loads(_mascot_ledger(mascots_dir).read_text(encoding="utf-8")).get("files")
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(files, dict):
        return {}
    return {key: value for key, value in files.items() if isinstance(key, str) and isinstance(value, list)}


@contextmanager
def _mascot_ledger_change(mascots_dir: Path) -> Iterator[Callable[[dict[str, list[int] | None]], None]]:
    """Yield a writer that sets (an identity) or drops (None) entries before files change; undone if they fail."""
    path = _mascot_ledger(mascots_dir)
    before: list[bytes | None] = []  # the record as it was, kept at the first write

    def write(changes: dict[str, list[int] | None]) -> None:
        current = mascots_from_apps(mascots_dir)
        wanted = {key: value for key, value in {**current, **changes}.items() if value is not None}
        if wanted == current:
            return
        if not before:
            before.append(path.read_bytes() if path.exists() else None)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"files": wanted}, indent=2, sort_keys=True), encoding="utf-8")

    try:
        yield write
    except BaseException:
        if before:
            try:
                if before[0] is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(before[0])
            except OSError:
                pass  # a leftover entry pins an identity no file has, so Apps leaves that file alone
        raise


def install_mascot_package(
    package: list[tuple[str, Path, dict[str, Any]]], mascots_dir: Path, *, by_apps: bool = False
) -> None:
    """Validate a staged copy with the engine's validator, then move assets into place and manifests last.

    Raises ValueError (naming each file, code and field) or OSError; on either, nothing new stays in the library.
    Installing a package again replaces its own files, so an author can rebuild and reinstall; other files in its
    asset folders stay. Apps (by_apps) records the exact files it places; any other install, such as
    kollab --mascot install, drops them from that record, so Apps no longer repairs or removes them.
    """
    with _mascot_ledger_change(mascots_dir) as record:

        def before_moves(staged: dict[str, Path]) -> None:  # moves keep each file's inode and mtime
            record({rel: _file_identity(file) if by_apps else None for rel, file in staged.items()})

        _install_mascot_files(package, mascots_dir, before_moves, mascots_from_apps(mascots_dir) if by_apps else None)


def _install_mascot_files(
    package: list[tuple[str, Path, dict[str, Any]]],
    mascots_dir: Path,
    before_moves: Callable[[dict[str, Path]], None],
    placed_by_apps: dict[str, list[int]] | None,
) -> None:
    from kollabor_engine.mascots import build_catalog

    if not package:
        raise ValueError(
            "the folder has no character or part manifest "
            "(package.json and package-lock.json are npm files, so name each manifest after its ID)"
        )
    for _, path, manifest in package:
        item_id = manifest.get("id")
        # The engine catalog's ID rule, checked before an ID becomes a folder name.
        if (
            not isinstance(item_id, str)
            or len(item_id) > 64
            or not re.fullmatch(r"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+", item_id)
        ):
            raise ValueError(f"{path.name}: invalid_id at id")
        visual = manifest.get("visual")
        assets = [("poster", manifest.get("poster"))] if "poster" in manifest else []
        if isinstance(visual, dict) and "model" in visual:
            assets.append(("visual.model", visual["model"]))
        for field, name in assets:
            if (
                not isinstance(name, str)
                or not name
                or ".." in name
                or "/" in name
                or "\\" in name
                or (path.parent / name).is_symlink()
                or not (path.parent / name).is_file()
            ):
                raise ValueError(f"{path.name}: invalid_asset at {field}")
    directories = [mascots_dir]
    directories.extend(mascots_dir / folder for folder in {folder for folder, _, _ in package})
    asset_ids = {manifest["id"] for _, _, manifest in package if _mascot_assets(manifest)}
    if asset_ids:
        directories.append(mascots_dir / "assets")
        directories.extend(mascots_dir / "assets" / item_id for item_id in asset_ids)
    for directory in directories:
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"{directory}: not a safe directory")
    taken = _mascot_ids_elsewhere(package, mascots_dir)
    clash = sorted({manifest["id"] for _, _, manifest in package} & taken.keys())
    if clash:
        clashes = [f"{taken[item_id]}: duplicate_id at id ({item_id} is already in your library)" for item_id in clash]
        raise ValueError("; ".join(clashes))
    # Only the package's own regular files are replaced: a folder or link in their place, or a same-named
    # manifest that holds another item, is the person's and stays.
    targets = [mascots_dir / folder / path.name for folder, path, _ in package]
    targets += [mascots_dir / "assets" / m["id"] / name for _, _, m in package for name in _mascot_assets(m)]
    for target in targets:
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError(f"{target.relative_to(mascots_dir).as_posix()}: not a safe file")
    for folder, path, manifest in package:
        existing = mascots_dir / folder / path.name
        if existing.exists():
            try:
                other = json.loads(existing.read_text(encoding="utf-8")).get("id")
            except (OSError, ValueError, AttributeError):
                other = None
            if other != manifest["id"]:
                raise ValueError(f"{folder}/{path.name}: other_item at id (it is not {manifest['id']}, so it stays)")
    # An asset file is the package's own when the installed manifest names it (a reinstall) or it holds the package's
    # own bytes (its manifest was taken out and the file left behind), so nothing of the person's is written over.
    # For Apps it must also be the exact file Apps placed: a copy the person put back by hand stays theirs.
    def left_behind(asset: Path, shipped: Path) -> bool:
        if _same_file(asset, shipped) is not True:
            return False
        rel = asset.relative_to(mascots_dir).as_posix()
        return placed_by_apps is None or placed_by_apps.get(rel) == _file_identity(asset)

    for folder, path, manifest in package:
        try:
            installed = json.loads((mascots_dir / folder / path.name).read_text(encoding="utf-8"))
            owned = set(_mascot_assets(installed)) if isinstance(installed, dict) else set()
        except (OSError, ValueError):
            owned = set()
        for name in _mascot_assets(manifest):
            asset = mascots_dir / "assets" / manifest["id"] / name
            if asset.exists() and name not in owned and not left_behind(asset, path.parent / name):
                rel = asset.relative_to(mascots_dir).as_posix()
                raise ValueError(f"{rel}: other_file (it is not from this package, so it stays)")
    root_exists = mascots_dir.exists()
    # What the library already reports, so the install is refused only for problems it causes.
    before = build_catalog(mascots_dir) if root_exists else None
    known = {(e["file"], e["code"], e["field"]) for e in before.errors} if before else set()
    kept = {item["id"] for item in before.items if item.get("source") == "local"} if before else set()
    mascots_dir.mkdir(parents=True, exist_ok=True)
    try:
        staging = Path(tempfile.mkdtemp(dir=mascots_dir, prefix=".apps-"))
    except BaseException:
        if not root_exists:
            mascots_dir.rmdir()
        raise
    placed: list[Path] = []
    backups: list[tuple[Path, Path]] = []
    created_dirs: list[Path] = []
    keep_staging = False
    try:
        for folder, path, manifest in package:
            (staging / folder).mkdir(exist_ok=True)
            shutil.copyfile(path, staging / folder / path.name)
            for asset in _mascot_assets(manifest):
                (staging / "assets" / manifest["id"]).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path.parent / asset, staging / "assets" / manifest["id"] / asset)
        snapshot = build_catalog(staging)
        names = {path.name[:128] for _, path, _ in package}  # the engine cuts diagnostic file names to 128
        problems = [f"{e['file']}: {e['code']} at {e['field']}" for e in snapshot.errors if e["file"] in names]
        loaded = {item["id"] for item in snapshot.items if item.get("source") == "local"}
        if problems or loaded != {manifest["id"] for _, _, manifest in package}:
            raise ValueError("; ".join(problems) or "the package did not load")
        moves = []
        for _, _, manifest in package:  # assets first, file by file, so the folder's other files stay
            staged = staging / "assets" / manifest["id"]
            if staged.is_dir():
                target = mascots_dir / "assets" / manifest["id"]
                moves.extend((asset, target / asset.name) for asset in sorted(staged.iterdir()))
        for folder, path, _ in sorted(package, key=lambda entry: entry[0] != "parts"):  # manifests last
            moves.append((staging / folder / path.name, mascots_dir / folder / path.name))
        before_moves({target.relative_to(mascots_dir).as_posix(): source for source, target in moves})
        for index, (source, target) in enumerate(moves):
            missing = []
            parent = target.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                created_dirs.append(directory)
            if target.exists() or target.is_symlink():
                backup = staging / f"backup-{index}"
                os.replace(target, backup)
                backups.append((backup, target))
            os.replace(source, target)
            placed.append(target)
        snapshot = build_catalog(mascots_dir)
        # The package's own files passed in staging, so only an error the library did not report before is
        # one this install caused; a package file that failed here is missing from `loaded` below.
        problems = [
            f"{e['file']}: {e['code']} at {e['field']}"
            for e in snapshot.errors
            if (e["file"], e["code"], e["field"]) not in known
        ]
        loaded = {item["id"] for item in snapshot.items if item.get("source") == "local"}
        if problems or not {manifest["id"] for _, _, manifest in package} | kept <= loaded:
            raise ValueError("; ".join(problems) or "the package did not load")
    except BaseException:
        try:
            for target in reversed(placed):
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                else:
                    target.unlink(missing_ok=True)
            for backup, target in reversed(backups):
                os.replace(backup, target)
            for directory in reversed(created_dirs):
                directory.rmdir()
        except BaseException:
            keep_staging = True  # preserve backups if the filesystem also rejects restoration
            raise
        raise
    finally:
        if not keep_staging:
            shutil.rmtree(staging, ignore_errors=True)
            if not root_exists:
                try:
                    mascots_dir.rmdir()
                except OSError:
                    pass


def new_mascot_folder(starter: str, folder: Path, examples: Path | None = None) -> str:
    """Copy a bundled starter to a new folder, renamed so every ID becomes local.<folder name>[-suffix]."""
    if starter not in MASCOT_STARTERS:
        raise ValueError(f"no starter named {starter}; pick {', '.join(MASCOT_STARTERS)}")
    slug = folder.name
    if not _MASCOT_SLUG_RE.fullmatch(slug):
        raise ValueError(
            "the folder name becomes the ID: it starts with a letter and has lowercase letters, digits and dashes,"
            " at most 40"
        )
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} is not empty")
    source = (examples or _bundled_mascot_examples() or Path("/nonexistent")) / starter
    if not source.is_dir():
        raise ValueError("this copy of Kollab has no starter files")
    old, new = f"local.{starter}", f"local.{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.iterdir()):
        if not path.is_file():
            continue
        target = folder / path.name.replace(old, new)
        if path.suffix in (".json", ".mjs", ".py", ".md"):
            target.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        else:
            shutil.copyfile(path, target)
    if shutil.which("git"):  # a repository, so every change the author or an agent makes can be undone
        subprocess.run(["git", "init", "-q"], cwd=folder, capture_output=True, check=False, timeout=30)
    return new


def _input_value(inp: dict[str, Any], values: dict[str, str]) -> str:
    """The value given for an input: "" when it was cleared, its default when none was given."""
    return (values[inp["name"]] or "") if inp["name"] in values else (inp.get("default") or "")


def required_unset(inputs: list[dict[str, Any]], values: dict[str, str]) -> list[dict[str, Any]]:
    """Required inputs left empty: no value given (or it was cleared) and no default."""
    return [inp for inp in inputs if inp.get("required") and not _input_value(inp, values)]


def _without(args: list[str], inputs: list[dict[str, Any]], skipped: set[str]) -> list[str]:
    """args minus what passes an input left empty: its docker -e pair, its mcp-remote --header, its optional argument.

    Docker would copy the variable from this computer's environment, and mcp-remote would send ${NAME} as text.
    """
    drops = [list(inp["drop"]) for inp in inputs if inp["name"] in skipped and inp.get("drop")]
    kept: list[str] = []
    i = 0
    while i < len(args):
        pair = args[i : i + 2]
        if len(pair) == 2 and (
            (pair[0] in ("-e", "--env") and pair[1] in skipped)
            or (pair[0] == "--header" and any("${" + name + "}" in pair[1] for name in skipped))
        ):
            i += 2
            continue
        drop = next((seq for seq in drops if args[i : i + len(seq)] == seq), None)
        if drop is not None:
            drops.remove(drop)
            i += len(drop)
            continue
        kept.append(args[i])
        i += 1
    return kept


def _library_badge(row: dict[str, Any]) -> str | None:
    """The Built-in or Local badge of a library skill with no catalog entry, else None."""
    return next((badge for badge in row["badges"] if badge in ("Built-in", "Local")), None)


def is_installed(row: dict[str, Any]) -> bool:
    """What "N installed" counts: anything added, except the skills that ship with Kollab."""
    return row["state"] == "added" and _library_badge(row) != "Built-in"


def _runtime_note(info: dict[str, Any] | None) -> str:
    if not info:
        return ""
    if info.get("error"):
        return f"error: {info['error']}"
    if info.get("connected"):
        tools = info.get("tool_count", 0)
        return f"connected · {tools} tool{'' if tools == 1 else 's'}"
    return ""


def _install_argv(method: dict[str, Any]) -> list[str]:
    manager, package = method["manager"], method["package"]
    if manager == "brew":
        return ["brew", "install", *(["--cask"] if method.get("cask") else []), package]
    if manager == "npm":
        return ["npm", "install", "-g", package]
    if manager == "uv":
        return ["uv", "tool", "install", package]
    return ["pipx", "install", package]


async def _run_argv(argv: list[str]) -> tuple[int, str]:
    """Run a catalog argv with no shell and stdin closed. Returns (exit code, output tail)."""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), CLI_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, f"timed out after {CLI_TIMEOUT_SECONDS} s"
    return proc.returncode or 0, output.decode(errors="replace")[-OUTPUT_TAIL_CHARS:]


def _download(url: str) -> BinaryIO:
    """Stream a codeload tarball into a spool file (memory first, disk past 8 MB)."""
    if not url.startswith("https://codeload.github.com/"):
        raise ValueError("skill archives come from codeload.github.com only")
    spool = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            while chunk := response.read(1024 * 1024):
                if spool.tell() + len(chunk) > DOWNLOAD_MAX_BYTES:
                    raise ValueError("the skill's repo archive is larger than 300 MB")
                spool.write(chunk)
    except BaseException as exc:
        spool.close()
        if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError):
            raise ConnectionError(
                "this computer could not reach GitHub. Check its internet connection and try again."
            ) from exc
        raise
    spool.seek(0)
    return spool  # type: ignore[return-value]


async def _fetch(url: str) -> BinaryIO:
    return await asyncio.to_thread(_download, url)


def _extract_skill(archive: bytes | BinaryIO, skill_path: str, folder: Path) -> None:
    """Write the regular files under skill_path from a codeload tarball into folder.

    One streaming pass, so a big repo never sits in memory. Only members under
    skill_path are checked and written: a link elsewhere in the repo is never
    extracted, so it does not block the skill. On an error the caller drops
    folder with whatever was written.
    """
    prefix = skill_path.strip("/") + "/"
    stream = io.BytesIO(archive) if isinstance(archive, bytes) else archive
    total = written = 0
    with stream, tarfile.open(fileobj=stream, mode="r|gz") as tar:
        for member in tar:
            top_and_rest = member.name.split("/", 1)
            if len(top_and_rest) != 2 or not top_and_rest[1].startswith(prefix):
                continue
            inner = top_and_rest[1][len(prefix) :]
            if member.isdir():
                continue
            # The write is folder / inner, so inner itself must stay relative ("a//b" makes it absolute).
            if not inner or PurePosixPath(inner).is_absolute() or ".." in PurePosixPath(inner).parts:
                raise ValueError(f"archive member {member.name!r} escapes its folder")
            if not member.isreg():
                raise ValueError(f"archive member {member.name!r} is a link or special file")
            total += member.size
            if total > SKILL_MAX_BYTES:
                raise ValueError("skill is larger than 5 MB")
            out = folder / inner
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(tar.extractfile(member).read())  # type: ignore[union-attr]
            written += 1
    if not written:
        raise ValueError(f"{skill_path} is not in the archive")


class AppsService:
    """Apps directory: row state, the Add / Remove / Turn On actions, and the installers.

    The constructor arguments are test seams; production callers pass nothing.
    """

    def __init__(
        self,
        catalog: dict[str, Any] | None = None,
        mcp_manager: MCPManager | None = None,
        home: Path | None = None,
        workspace: Path | None = None,
        which: Callable[[str], str | None] | None = None,
        run: Callable[[list[str]], Awaitable[tuple[int, str]]] | None = None,
        fetch: Callable[[str], Awaitable[bytes | BinaryIO]] | None = None,
        registry_get: Callable[[str], dict[str, Any]] | None = None,
        mascot_examples: Path | None = None,
    ) -> None:
        self.catalog = catalog if catalog is not None else load_catalog()
        self.mcp_manager = mcp_manager or MCPManager()
        self.home = Path(home) if home else Path.home()
        self.workspace = Path(workspace) if workspace else Path.cwd()
        self.which = which or shutil.which
        self.run = run or _run_argv
        self.fetch = fetch or _fetch
        self.registry_get = registry_get or registry.http_get
        self.skills_dir = self.home / ".kollab" / "skills"
        self.mascots_dir = self.home / ".kollab" / "mascots"
        self.mascot_examples = mascot_examples if mascot_examples is not None else _bundled_mascot_examples()

    # --- rows and sections -------------------------------------------------

    def rows(self, mcp_runtime: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Every catalog entry, MCP servers Add saved from the MCP Registry, then library skills with no entry.

        mcp_runtime maps server name to {"connected": bool, "tool_count": int, "error": str}
        when the caller knows the session's MCP state.
        """
        runtime = mcp_runtime or {}
        configured = (self.mcp_manager.load_config() or {}).get("servers", {})
        library = self._library()
        rows = [self._catalog_row(app, configured, runtime, library) for app in self.catalog["apps"]]
        catalog_ids = {f"{app['kind']}:{app['id']}" for app in self.catalog["apps"]}
        for key, server in configured.items():
            if isinstance(server, dict) and server.get("registry"):
                rows.append(self._registry_saved_row(key, server, runtime))
        for name, (skill, source) in library.items():
            if f"skill:{name}" not in catalog_ids:
                rows.append(self._library_row(skill, source))
        return rows

    def sections(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id = {row["id"]: row for row in rows}
        for_you = [
            row_id
            for row_id in self.catalog["recommended"]
            if row_id in by_id and by_id[row_id]["state"] not in ("added", "unavailable")
        ][:4]
        featured = [row_id for row_id in self.catalog["featured"] if row_id in by_id]
        sections: list[dict[str, Any]] = []
        if for_you:
            sections.append({"id": "for-you", "title": "For You", "ids": for_you})
        if featured:
            sections.append({"id": "featured", "title": "Featured", "ids": featured})
        groups = [(kind, title, kind, None) for kind, title in KIND_TITLES]
        # Library skills get their own sections after the catalog's, so the
        # skills you can add are not buried under the ones that ship with Kollab.
        groups += [
            ("your-skills", "Your Skills", "skill", "Local"),
            ("built-in", "Built-in Skills", "skill", "Built-in"),
            ("mascot", "Mascots", "mascot", None),  # after every skill section, so it does not split them
        ]
        for section_id, title, kind, badge in groups:
            group = sorted(
                (row for row in rows if row["kind"] == kind and _library_badge(row) == badge),
                key=lambda row: (row["state"] != "added", row["label"].casefold()),
            )
            if group:
                sections.append({"id": section_id, "title": title, "ids": [row["id"] for row in group]})
        return sections

    def missing_inputs(self, row_id: str, values: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Required MCP inputs with no value and no default. Empty for every other kind."""
        app = self._catalog_app(self._resolve(row_id))
        if app is None or app["kind"] != "mcp":
            return []
        return [dict(inp) for inp in required_unset(app["mcp"].get("inputs", []), values or {})]

    # --- the MCP Registry --------------------------------------------------

    async def registry_rows(self, query: str, mcp_runtime: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """MCP Registry servers for a search, best first, minus the ones the catalog already lists.

        Never raises: a registry that does not answer is said in ``note``.
        """
        q = " ".join(query.split())
        if len(q) < 2:
            return {"query": q, "rows": [], "note": "Type two or more letters to search the MCP Registry."}
        try:
            servers, overflow, errors = await registry.search(q, self.registry_get)
        except (OSError, ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            return {
                "query": q,
                "rows": [],
                "note": f"Could not search the MCP Registry ({registry.describe_error(exc)}).",
            }
        known = registry.catalog_refs(self.catalog)
        configured = (self.mcp_manager.load_config() or {}).get("servers", {})
        # Saved ones are rows already (``rows``), so a search lists each server once.
        saved = {server.get("registry") for server in configured.values() if isinstance(server, dict)}
        hits = [
            server
            for server in registry.rank(servers, q)
            if server["name"] not in saved and not registry.server_refs(server) & known
        ]
        rows = [
            self._registry_row(self._registry_entry(server), configured, mcp_runtime or {})
            for server in hits[: registry.SHOWN]
        ]
        rows.sort(key=lambda row: row["state"] == "unavailable")  # stable: rank order otherwise
        term = max(q.casefold().split(), key=len)
        if servers and not hits:
            note = "Every MCP Registry match is in the directory already."
        elif not hits and overflow:
            # Only the servers one search reads were checked against every word.
            note = f'None of the MCP Registry servers read match {q}. "{term}" matches too many: try a rarer word.'
        elif not hits:
            note = f"No MCP Registry servers match {q}."
        elif len(hits) > len(rows) or overflow:
            note = f"The top {len(rows)} of {len(hits)}{'+' if overflow else ''} matches. Add a word to narrow them."
        else:
            note = ""
        if errors:
            reason = registry.describe_error(errors[0])
            note = " ".join(filter(None, [f"Part of the search failed ({reason}), so this list may be short.", note]))
            for error in errors:
                if isinstance(error, urllib.error.HTTPError):
                    error.close()
        return {"query": q, "rows": rows, "note": note}

    async def registry_app(self, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """One registry server's entry and row, from its latest version. Raises OSError or ValueError."""
        server = await registry.fetch_server(name, self.registry_get)
        app = self._registry_entry(server)
        row = self._registry_row(app, (self.mcp_manager.load_config() or {}).get("servers", {}), {})
        first = "" if all(map(self.which, app["requires"])) else row["preview"]  # what Add installs before it
        return {**app, "id": row["server"], "first": first}, row

    async def form_target(self, row_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """A row and the entry behind it: catalog, MCP Registry, or None (a library skill)."""
        if row_id.startswith("registry:"):
            saved = next((row for row in self.rows() if row["id"] == row_id), None)
            if saved is not None:
                return saved, None  # saved already: Remove and Turn On need no registry call
            name = row_id.split(":", 1)[1]
            try:
                app, row = await self.registry_app(name)
            except (OSError, ValueError) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                raise ValueError(
                    f"Could not load {name} from the MCP Registry: {registry.describe_error(exc)}"
                ) from exc
            return row, app
        row = self._resolve(row_id)
        return row, self._catalog_app(row)

    # --- actions -----------------------------------------------------------

    async def add(
        self, row_id: str, values: dict[str, str] | None = None, confirm: str | None = None
    ) -> dict[str, Any]:
        """Add one app. A registry server also needs ``confirm``, the code its confirm step showed."""
        if row_id.startswith("registry:"):
            return await self._add_registry(row_id.split(":", 1)[1], values or {}, confirm)
        row = self._resolve(row_id)
        app = self._catalog_app(row)
        if row["state"] != "available" or app is None:
            reason = row["note"] if row["state"] == "unavailable" else f"{row['label']} is already {row['state']}"
            return _result(False, reason)
        if app["kind"] == "mcp":
            return await self._add_mcp(app, values or {})
        if app["kind"] == "cli":
            return await self._install(app, self._install_method(app["cli"]))
        if app["kind"] == "mascot":
            return await asyncio.to_thread(self._add_mascot, app)
        installed, failed = await self._install_tools(app)
        if failed:
            return failed
        result = await self._add_skill(app)
        result["message"] = " ".join([*installed, result["message"]])
        return result

    async def remove(self, row_id: str) -> dict[str, Any]:
        row = self._resolve(row_id)
        app_id = row.get("server") or row["id"].split(":", 1)[1]
        if row["kind"] == "mcp" and "remove" in row["actions"]:
            config = await asyncio.to_thread(self.mcp_manager.load_config)
            expected = (config or {}).get("servers", {}).get(app_id)
            await run_mcp_mutation(self.mcp_manager.remove_server, app_id, expected=expected)
            return _result(True, f"Removed {row['label']}.", mcp_changed=True)
        if row["kind"] == "skill" and "remove" in row["actions"]:
            shutil.rmtree(self.skills_dir / app_id)
            return _result(True, f"Removed {row['label']}.", skills_changed=True)
        if row["kind"] == "mascot" and "remove" in row["actions"]:
            try:
                await asyncio.to_thread(self._remove_mascot, self._catalog_app(row) or {})
            except (OSError, ValueError) as exc:
                return _result(False, f"Could not remove {row['label']}: {exc}")
            return _result(True, f"Removed {row['label']}.")
        if row["kind"] == "mcp" and row["state"] != "available":
            raise ValueError(f"{row['label']} was set up outside Apps, so Apps leaves it alone")
        raise ValueError(f"{row['label']} can't be removed from Apps")

    async def enable(self, row_id: str) -> dict[str, Any]:
        row = self._resolve(row_id)
        if "enable" not in row["actions"]:
            raise ValueError(f"{row['label']} is not off")
        app_id = row.get("server") or row["id"].split(":", 1)[1]
        app = self._catalog_app(row) or {}
        secrets = {inp["name"] for inp in app.get("mcp", {}).get("inputs", []) if inp.get("secret")}
        config = await asyncio.to_thread(self.mcp_manager.load_config)
        server = (config or {}).get("servers", {}).get(app_id, {})
        # Add saves a registry server's variables only when set or required, so an empty one is a required one.
        wanted = server.get("env", {}).keys() if server.get("registry") else secrets
        empty = sorted(name for name, value in server.get("env", {}).items() if name in wanted and not value)
        if empty:
            raise ValueError(f"Set {', '.join(empty)} with /mcp setup before turning on {row['label']}.")
        result = await run_mcp_mutation(self.mcp_manager.enable_server, app_id, expected=server)
        if not result.get("success"):
            raise ValueError(result.get("error", f"could not turn on {row['label']}"))
        return _result(True, f"Turned on {row['label']}.", mcp_changed=True)

    # --- row state ---------------------------------------------------------

    def _library(self) -> dict[str, tuple[Skill, str]]:
        """Skills by name across the three tiers. A higher tier wins a name clash."""
        tiers = [
            (get_bundled_skills_dir(), "bundled"),
            (self.skills_dir, "global"),
            (get_local_config_directory(self.workspace) / "skills", "local"),
        ]
        found: dict[str, tuple[Skill, str]] = {}
        for tier_dir, source in tiers:
            if tier_dir is None or not tier_dir.is_dir():
                continue
            for entry in sorted(tier_dir.iterdir()):
                if entry.name.startswith(".") or not entry.is_dir():
                    continue
                skill = Skill.from_directory(entry, source=source)
                if skill is not None:
                    found[skill.name] = (skill, source)
        return found

    def _catalog_row(
        self,
        app: dict[str, Any],
        configured: dict[str, Any],
        runtime: dict[str, dict[str, Any]],
        library: dict[str, tuple[Skill, str]],
    ) -> dict[str, Any]:
        kind = app["kind"]
        if kind == "mcp":
            state, note, preview, actions, *get = self._mcp_state(app, configured, runtime)
        elif kind == "cli":
            state, note, preview, actions, *get = self._cli_state(app)
        elif kind == "mascot":
            state, note, preview, actions, *get = self._mascot_state(app)
        else:
            state, note, preview, actions, *get = self._skill_state(app, library)
        return {
            "id": f"{kind}:{app['id']}",
            "label": app["name"],
            "detail": app["description"],
            "group": kind,
            "kind": kind,
            "publisher": app["publisher"],
            "homepage": app["homepage"],
            "icon": app.get("icon"),
            "tags": app.get("tags", []),
            "state": state,
            "note": note,
            "badges": [KIND_BADGE[kind]],
            "preview": preview,
            "actions": actions,
            "get": get[0] if get else None,
        }

    @staticmethod
    def _library_row(skill: Skill, source: str) -> dict[str, Any]:
        return {
            "id": f"skill:{skill.name}",
            "label": skill.name,
            "detail": skill.description,
            "group": "skill",
            "kind": "skill",
            "publisher": "",
            "homepage": "",
            "icon": None,
            "tags": [],
            "state": "added",
            "note": "",
            "badges": ["Skill", "Built-in" if source == "bundled" else "Local"],
            "preview": "",
            "actions": [],
        }

    def _mcp_state(
        self, app: dict[str, Any], configured: dict[str, Any], runtime: dict[str, dict[str, Any]]
    ) -> tuple[Any, ...]:
        mcp = app["mcp"]
        preview = _mcp_preview(mcp)
        server = configured.get(app["id"])
        if isinstance(server, dict) and server.get("registry"):
            # Its own row lists it. This one would claim another server's command as the catalog's.
            return "unavailable", f"A server from the MCP Registry is saved as {app['id']}", preview, []
        if server is not None:
            note = _runtime_note(runtime.get(app["id"]))
            # A server set up by hand under a catalog id keeps its config: no Remove.
            remove = ["remove"] if server.get(MCP_MARKER) == "apps" else []
            if server.get("enabled", False):
                return "added", note, preview, remove
            return "off", note, preview, ["enable", *remove]
        return self._not_added(app, preview)

    def _not_added(self, app: dict[str, Any], preview: str) -> tuple[Any, ...]:
        """State, note, preview and actions of an app by the programs it needs, then where to get one of them."""
        tools, unmet = self._tools_first(app)
        if unmet:  # it is no use until the program is there
            names = self._names(unmet)
            note = f"{' and '.join(names)} {'is' if len(names) == 1 else 'are'} not installed on this computer."
            return "unavailable", note, preview, [], self._download(unmet)
        if tools:  # Add installs the tool first, with the catalog's own install command
            first = [shlex.join(_install_argv(self._install_method(tool["cli"]))) for tool in tools]
            note = f"Installs {', '.join(tool['name'] for tool in tools)} first"
            return "available", note, "; ".join([*first, preview]), ["add"]
        return "available", "", preview, ["add"]

    def _program(self, exe: str) -> str:
        """The program to install for ``exe``: npx comes with Node.js. Only npx itself when Node.js is there."""
        whole = COMES_WITH.get(exe, exe)
        return exe if self.which(whole) else whole

    def _names(self, exes: list[str]) -> list[str]:
        """What people call the programs to install for these, each once."""
        tools = {app["cli"]["bin"]: app["name"] for app in self.catalog["apps"] if app["kind"] == "cli"}
        programs = dict.fromkeys(map(self._program, exes))
        return [tools.get(program) or PROGRAM_NAMES.get(program, program) for program in programs]

    def _download(self, exes: list[str]) -> dict[str, str] | None:
        """The row's button for the first of these with an installer of its own."""
        program = next((program for program in map(self._program, exes) if program in DOWNLOADS), None)
        return {"label": f"Get {PROGRAM_NAMES[program]}", "url": DOWNLOADS[program]} if program else None

    def _cli_state(self, app: dict[str, Any]) -> tuple[Any, ...]:
        cli = app["cli"]
        if self.which(cli["bin"]):
            return "added", "", "", []
        method = self._install_method(cli)
        if method is not None:
            return "available", "", shlex.join(_install_argv(method)), ["add"]
        managers = [method["manager"] for method in cli["install"]]
        names = self._names(managers)
        which = "which is not" if len(names) == 1 else "and neither is"
        note = f"Kollab installs it with {' or '.join(names)}, {which} installed on this computer."
        return "unavailable", note, "", [], self._download([cli["bin"], *managers])

    def _skill_state(
        self, app: dict[str, Any], library: dict[str, tuple[Skill, str]]
    ) -> tuple[Any, ...]:
        spec = app["skill"]
        if app["id"] not in library:
            return self._not_added(app, f"{spec['repo']}@{spec['ref']}:{spec['path']}")
        marker = self.skills_dir / app["id"] / APP_MARKER
        return "added", "", "", ["remove"] if marker.exists() else []

    # --- mascots -------------------------------------------------------------

    def _mascot_package(self, app: dict[str, Any]) -> list[tuple[str, Path, dict[str, Any]]]:
        """(library folder, example manifest, manifest) for each character and part in the app's example folder."""
        if self.mascot_examples is None:
            return []
        return read_mascot_package(self.mascot_examples / app["mascot"]["example"])

    def _mascot_state(self, app: dict[str, Any]) -> tuple[str, str, str, list[str]]:
        """Added when every manifest and asset is in the library as Apps wrote it; Apps removes only what it wrote."""
        try:
            package = self._mascot_package(app)
        except (OSError, ValueError):
            package = []
        if not package:
            return "unavailable", "This copy of Kollab has no files for it", "", []

        manifests = [_same_file(self.mascots_dir / folder / path.name, path) for folder, path, _ in package]
        # The assets of each manifest Apps wrote count too: a reinstall can keep a manifest and change its poster,
        # and Add would write over them. Once some of the package is in, a changed file left where a taken-out
        # manifest's asset goes is the person's too (Add would refuse it); with none of it in, Add's refusal says so.
        assets = [
            _same_file(self.mascots_dir / "assets" / manifest["id"] / name, path.parent / name)
            for (_, path, manifest), written in zip(package, manifests)
            if written or (written is None and True in manifests)
            for name in _mascot_assets(manifest)
        ]
        if False in manifests or False in assets:
            return "added", "Your own copy is installed, so Apps leaves it alone", "", []
        owned = mascots_from_apps(self.mascots_dir)
        present = [rel for rel in _mascot_files(package) if (self.mascots_dir / rel).exists()]
        if True in manifests and any(owned.get(rel) != _file_identity(self.mascots_dir / rel) for rel in present):
            # Put in another way (kollab --mascot install, a copy by hand): Apps neither repairs nor removes it.
            return "added", "Your own copy is installed, so Apps leaves it alone", "", []
        if all(manifests) and all(assets):
            return "added", "", "", ["remove"]
        if True in manifests:  # the engine hides an item whose asset is gone; Add writes the missing files again
            return "available", "Some of its files are missing, so Add puts them back", "", ["add"]
        return "available", "", "", ["add"]

    def _add_mascot(self, app: dict[str, Any]) -> dict[str, Any]:
        try:
            package = self._mascot_package(app)
            if not package:
                raise ValueError("this copy of Kollab has no files for it")
            install_mascot_package(package, self.mascots_dir, by_apps=True)
        except (OSError, ValueError) as exc:
            return _result(False, f"Could not add {app['name']}: {exc}")
        return _result(True, f"Added {app['name']}. Pick it in Agent Settings, under Appearance.")

    def _remove_mascot(self, app: dict[str, Any]) -> None:
        with _mascot_ledger_change(self.mascots_dir) as record:
            record(dict.fromkeys(_mascot_files(self._mascot_package(app))))
            self._remove_mascot_files(app)

    def _remove_mascot_files(self, app: dict[str, Any]) -> None:
        """Take out only the files Apps wrote, manifests first; if any of them cannot move, all of them go back.

        Each file moves into a holding folder inside the library before anything is deleted, so a refused step
        leaves the package installed. Other files in an asset folder stay, and the folder goes only when empty.
        """
        package = self._mascot_package(app)
        directories = [self.mascots_dir, self.mascots_dir / "assets"]
        directories += [self.mascots_dir / folder for folder in {folder for folder, _, _ in package}]
        directories += [self.mascots_dir / "assets" / manifest["id"] for _, _, manifest in package]
        for directory in directories:
            if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
                raise ValueError(f"{directory}: not a safe directory")
        files = [self.mascots_dir / folder / path.name for folder, path, _ in package]
        for _, _, manifest in package:
            files.extend(self.mascots_dir / "assets" / manifest["id"] / name for name in _mascot_assets(manifest))
        for path in files:
            if path.exists() and not path.is_file() and not path.is_symlink():
                raise ValueError(f"{path}: not a safe file")
        holding = Path(tempfile.mkdtemp(dir=self.mascots_dir, prefix=".apps-"))
        moved: list[tuple[Path, Path]] = []
        try:
            for index, path in enumerate(files):
                if path.exists() or path.is_symlink():
                    os.replace(path, holding / str(index))
                    moved.append((holding / str(index), path))
        except BaseException:
            for held, path in reversed(moved):
                os.replace(held, path)  # if this fails too, the files stay in the holding folder
            shutil.rmtree(holding, ignore_errors=True)
            raise
        shutil.rmtree(holding, ignore_errors=True)
        for _, _, manifest in package:
            try:
                (self.mascots_dir / "assets" / manifest["id"]).rmdir()
            except OSError:
                pass  # missing, or holds the person's own files

    def _registry_entry(self, server: dict[str, Any]) -> dict[str, Any]:
        """The Apps entry of a registry server, run by a program that is here, or else by one that Add can install."""
        return registry.to_app(
            server, lambda exe: bool(self.which(exe)), lambda exe: not self._tools_first({"requires": [exe]})[1]
        )

    def _registry_key(self, app: dict[str, Any], configured: dict[str, Any]) -> str | None:
        """The server name a registry entry has, or would get, in the MCP settings. None when every name is taken.

        Catalog ids stay reserved even when not added, so a later catalog Add never finds a registry server there.
        """
        candidates = registry.candidate_ids(app["registry"])
        for key in candidates:
            server = configured.get(key)
            if isinstance(server, dict) and server.get("registry") == app["registry"]:
                return key
        reserved = {entry["id"] for entry in self.catalog["apps"] if entry["kind"] == "mcp"}
        return next((key for key in candidates if key not in reserved and key not in configured), None)

    def _registry_saved_row(
        self, key: str, server: dict[str, Any], runtime: dict[str, dict[str, Any]]
    ) -> dict[str, Any]:
        """A registry server Add saved, from its settings entry: no registry call needed to list or remove it."""
        name = str(server["registry"])
        remove = ["remove"] if server.get(MCP_MARKER) == "apps" else []
        state, actions = ("added", remove) if server.get("enabled", False) else ("off", ["enable", *remove])
        return {
            "id": f"registry:{name}",
            "server": key,
            "label": str(server.get("title") or key),
            "detail": str(server.get("description") or ""),
            "group": "mcp",
            "kind": "mcp",
            "publisher": name.rpartition("/")[0],
            "homepage": str(server.get("homepage") or ""),
            "icon": None,
            "tags": [],
            "state": state,
            "note": _runtime_note(runtime.get(key)),
            "badges": ["Registry"],  # its section already says MCP; a phone-width row keeps room for the name
            "preview": _mcp_preview(server),
            "actions": actions,
        }

    def _registry_row(
        self, app: dict[str, Any], configured: dict[str, Any], runtime: dict[str, dict[str, Any]]
    ) -> dict[str, Any]:
        key = self._registry_key(app, configured)
        saved = configured.get(key) if key else None
        if isinstance(saved, dict) and saved.get("registry") == app["registry"]:
            return self._registry_saved_row(key, saved, runtime)  # type: ignore[arg-type]
        mcp = app["mcp"]
        preview = _mcp_preview(mcp)
        state, get = "unavailable", []
        if app["unsupported"]:
            note = app["unsupported"]
        elif key is None:
            note = f"Another MCP server already uses the name {app['id']}"
        else:
            state, note, preview, _, *get = self._not_added(app, preview)
            if state == "available":
                note = f"{note}. {registry.NOT_REVIEWED}" if note else registry.NOT_REVIEWED
        return {
            "id": f"registry:{app['registry']}",
            "server": key or app["id"],
            "label": app["name"],
            "detail": app["description"],
            "group": "mcp",
            "kind": "mcp",
            "publisher": app["publisher"],
            "homepage": app["homepage"],
            "icon": None,
            "tags": [],
            "state": state,
            "note": note,
            "badges": ["Registry"],  # its section already says MCP; a phone-width row keeps room for the name
            "preview": preview,
            "actions": ["add"] if state == "available" else [],
            "get": get[0] if get else None,
        }

    # --- add paths ---------------------------------------------------------

    def _resolve(self, row_id: str) -> dict[str, Any]:
        rows = self.rows()
        if ":" in row_id:
            matches = [row for row in rows if row["id"] == row_id]
        else:
            matches = [row for row in rows if row["id"].split(":", 1)[1] == row_id]
        if not matches:
            raise ValueError(f"No app named {row_id!r}")
        if len(matches) > 1:
            raise ValueError(f"{row_id!r} matches more than one app; use kind:id")
        return matches[0]

    def _catalog_app(self, row: dict[str, Any]) -> dict[str, Any] | None:
        kind, app_id = row["kind"], row["id"].split(":", 1)[1]
        return next((app for app in self.catalog["apps"] if app["kind"] == kind and app["id"] == app_id), None)

    def _tools_first(self, app: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
        """An app's missing `requires`: catalog CLI tools Add can install first, and those none can."""
        tools: list[dict[str, Any]] = []
        unmet: list[str] = []
        for exe in app.get("requires", []):
            if self.which(exe):
                continue
            program = self._program(exe)
            tool = next(
                (
                    entry
                    for entry in self.catalog["apps"]
                    if entry["kind"] == "cli" and entry["cli"]["bin"] == program and self._install_method(entry["cli"])
                ),
                None,
            )
            if tool is None:
                unmet.append(exe)
            elif tool not in tools:
                tools.append(tool)
        return tools, unmet

    async def _install_tools(self, app: dict[str, Any]) -> tuple[list[str], dict[str, Any] | None]:
        """Install the tools ``app`` needs first: what to say about them, and the result of the one that failed."""
        installed: list[str] = []
        # Every command is chosen here, before the first wait: these are the ones the confirm step showed.
        chosen = [(tool, self._install_method(tool["cli"])) for tool in self._tools_first(app)[0]]
        for tool, method in chosen:
            result = await self._install(tool, method)
            if not result["ok"]:
                return installed, result
            installed.append(result["message"])
        missing = [exe for exe in app.get("requires", []) if not self.which(exe)]
        if missing:
            again = f"Kollab does not find {' and '.join(missing)} yet. Restart Kollab, then try again."
            return installed, _result(False, " ".join([*installed, again]))
        return installed, None

    def _install_method(self, cli: dict[str, Any]) -> dict[str, Any] | None:
        return next((method for method in cli["install"] if self.which(method["manager"])), None)

    async def _add_mcp(
        self, app: dict[str, Any], values: dict[str, str], extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        mcp = app["mcp"]
        inputs = mcp.get("inputs", [])
        unset = required_unset(inputs, values)
        needed = [inp["label"] for inp in unset if not inp.get("secret")]
        if needed:
            return _result(False, f"Needs {', '.join(needed)}")
        installed, failed = await self._install_tools(app)
        if failed:
            return failed

        builtins = {"workspace": str(self.workspace), "home": str(self.home)}
        env: dict[str, str] = {}
        arg_values: dict[str, str] = {}
        for inp in inputs:
            value = TOKEN_RE.sub(lambda m: builtins.get(m.group(1), m.group(0)), _input_value(inp, values))
            if inp.get("to", "env") == "env":
                if value or inp.get("required"):  # "" is not "unset" to every server
                    env[inp["name"]] = value
            else:
                arg_values[inp["name"]] = value
        skipped = {inp["name"] for inp in inputs if inp["name"] not in env and not arg_values.get(inp["name"])}
        args = [
            TOKEN_RE.sub(lambda m: arg_values.get(m.group(1), builtins.get(m.group(1), m.group(0))), arg)
            for arg in _without(mcp.get("args", []), inputs, skipped)
        ]

        connection = (
            {"type": "http", "url": TOKEN_RE.sub(lambda m: arg_values.get(m.group(1), m.group(0)), mcp["url"])}
            if mcp.get("type") == "http"
            else {"type": "stdio", "command": mcp["command"], "args": args}
        )
        entry = {
            **connection,
            "env": env,
            "enabled": not unset,
            "description": app["description"],
            MCP_MARKER: "apps",
            **(extra or {}),
        }
        try:
            await run_mcp_mutation(self.mcp_manager.upsert_server, app["id"], entry, only_if_absent=True)
        except (ValueError, OSError) as exc:
            return _result(False, " ".join([*installed, str(exc)]))
        added = f"Added {app['name']}."
        if unset:
            names = ", ".join(inp["name"] for inp in unset)
            added = f"Added {app['name']} off. Set {names} with /mcp setup, then turn it on."
        return _result(True, " ".join([*installed, added]), mcp_changed=True)

    async def _add_registry(self, name: str, values: dict[str, str], confirm: str | None) -> dict[str, Any]:
        try:
            app, row = await self.registry_app(name)
        except (OSError, ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            return _result(False, f"Could not load {name} from the MCP Registry: {registry.describe_error(exc)}")
        if row["state"] != "available":
            return _result(
                False, row["note"] if row["state"] == "unavailable" else f"{row['label']} is already {row['state']}"
            )
        # Save only what the confirm step showed: the registry can change in between.
        kind = "connection" if app["mcp"].get("type") == "http" else "command"
        if not confirm:
            return _result(False, f"{row['label']} needs its confirm step: /mcp add {row['id']} shows the {kind}.")
        if confirm != registry.fingerprint(app):
            subject = "What Add connects to" if kind == "connection" else "What Add runs"
            return _result(False, f"{subject} for this server has changed. Check the {kind} again, then Add.")
        extra = {"registry": name, "title": app["name"], "homepage": app["homepage"], "version": app["version"]}
        return await self._add_mcp(app, values, extra)

    async def _install(self, app: dict[str, Any], method: dict[str, Any] | None) -> dict[str, Any]:
        """Add a CLI tool, one install of it at a time: Homebrew refuses a second one while the first runs."""
        async with _installs.setdefault(app["cli"]["bin"], asyncio.Lock()):
            if self.which(app["cli"]["bin"]):  # by another Add, meanwhile
                return _installed(app)
            return await self._add_cli(app, method)

    async def _add_cli(self, app: dict[str, Any], method: dict[str, Any] | None) -> dict[str, Any]:
        cli = app["cli"]
        if method is None:
            return _result(False, self._cli_state(app)[1])
        argv = _install_argv(method)
        try:
            code, tail = await self.run(argv)
        except OSError as exc:
            return _result(False, f"Could not start {argv[0]}: {exc}")
        if code != 0:
            return _result(False, f"{app['name']} install failed (exit {code}):\n{tail}")
        if not self.which(cli["bin"]):
            return _result(
                False, f"Installed {app['name']}, but Kollab does not find it yet. Restart Kollab, then try again."
            )
        return _installed(app)

    async def _add_skill(self, app: dict[str, Any]) -> dict[str, Any]:
        spec = app["skill"]
        url = f"https://codeload.github.com/{spec['repo']}/tar.gz/{spec['ref']}"
        target = self.skills_dir / app["id"]
        try:
            archive = await self.fetch(url)
            self.skills_dir.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(dir=self.skills_dir, prefix=f".{app['id']}-"))
            try:
                folder = staging / app["id"]
                await asyncio.to_thread(_extract_skill, archive, spec["path"], folder)
                if Skill.from_directory(folder, source="global") is None:
                    raise ValueError(f"SKILL.md is missing or its name is not {app['id']}")
                marker = {
                    "id": app["id"],
                    "repo": spec["repo"],
                    "path": spec["path"],
                    "ref": spec["ref"],
                    "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
                (folder / APP_MARKER).write_text(json.dumps(marker, indent=2))
                os.replace(folder, target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        except (OSError, ValueError, tarfile.TarError) as exc:
            return _result(False, f"Could not add {app['name']}: {exc}")
        return _result(True, f"Added {app['name']} to your skills.", skills_changed=True)
