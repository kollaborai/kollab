"""Create Plugin's engine: the design being made, the agent that fills it, and turning it into a plugin.

The design and the agent are in `panel_engine.py`, which every made plugin also ships.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import APIRouter, HTTPException

LOGGER = logging.getLogger(__name__)
MADE_ID = re.compile(r"generated-[a-f0-9]{24}")
FILES_USE = "files:the text files in the folder you pick"


def _load_panel_engine() -> ModuleType:
    """The file next to this one. The engine runs a plugin's entry file alone, so a plain import finds nothing.

    Read and run by hand: an import would leave a cached copy in the plugin's folder, and Kollab turns a plugin off when
    its files are not the approved ones any more.
    """
    path = Path(__file__).with_name("panel_engine.py")
    module = ModuleType("_create_plugin_panel_engine")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    return module


panel_engine = _load_panel_engine()
Problem = panel_engine.Problem


def _made_folder(ctx: Any) -> Path:
    data = Path(ctx.data)
    parent = data / "generated-plugins"
    if data.is_symlink() or parent.is_symlink():
        raise Problem("Kollab's own plugin folder was replaced by a link.", 409)
    return parent


def _made_plugins(ctx: Any) -> dict[str, dict[str, Any]]:
    """Receipts of the plugins made here whose folder still exists, by id."""
    parent = _made_folder(ctx)
    receipts = panel_engine.read_json(Path(ctx.data) / "made.json") or {}
    return {
        made_id: receipt for made_id, receipt in receipts.items()
        if MADE_ID.fullmatch(made_id) and (parent / made_id).is_dir() and not (parent / made_id).is_symlink()
    }


def _uses(design: dict[str, Any], include_agents: bool) -> list[str]:
    opens = any(block["type"] == "documents" for page in design["pages"] for panel in page["panels"] for block in panel["blocks"])
    return [*(["agents"] if include_agents else []), *([FILES_USE] if opens else [])]


def _write_plugin(ctx: Any, folder: Path, made_id: str, design: dict[str, Any], include_agents: bool) -> None:
    """Kollab's own page and engine plus this design. Nothing the agent or the person wrote becomes code."""
    root = Path(ctx.root)
    if not (root / "web/dist/index.js").is_file():
        raise Problem("Create Plugin's own page is not built, so it cannot make plugins.", 503)
    (folder / "web/dist").mkdir(parents=True)
    (folder / "python").mkdir()
    for name in ("web/dist/index.js", "web/dist/index.css", "python/panel_engine.py", "THIRD-PARTY-NOTICES.md"):
        shutil.copyfile(root / name, folder / name)
    shutil.copytree(root / "licenses", folder / "licenses")
    (folder / "design.json").write_bytes(panel_engine.encode({**design, "applied": None}))
    library = panel_engine.Library(ctx)
    panels = {panel["id"] for page in design["pages"] for panel in page["panels"]}
    written = {key: {part: {panel: value for panel, value in about.get(part, {}).items() if panel in panels} for part in ("panels", "notes")}
               for key, about in library.written().items()}
    if written := {key: about for key, about in written.items() if about["panels"] or about["notes"]}:
        (folder / "documents.json").write_bytes(panel_engine.encode(written))
    documents = library.folder()
    if documents is not None and FILES_USE in _uses(design, include_agents):
        (folder / "folder.json").write_bytes(panel_engine.encode({"folder": str(documents)}))
    manifest = {
        "format": 1, "id": made_id, "name": design["name"], "version": "0.0.1", "description": "Made with Create Plugin.",
        "kollab": ">=0.36.0", "surface": "web", "engine": "python/panel_engine.py:make_router",
        "web": {"entry": "web/dist/index.js", "style": "web/dist/index.css"},
        "contributes": {
            "menu": [{"id": "workspace-menu", "label": design["name"], "icon": "layout", "open": {"page": "workspace"}}],
            "pages": [{"id": "workspace", "title": design["name"]}],
        },
        "uses": _uses(design, include_agents),
    }
    (folder / "kollab-plugin.json").write_bytes(panel_engine.encode(manifest))


def make_plugin(ctx: Any, design: Any, include_agents: Any) -> dict[str, Any]:
    """Save the design as a plugin. The same design again gives the same plugin, not a second one."""
    from kollabor.version import get_runtime_version
    from kollabor_plugins.packages import files_sha256, validate_manifest

    design = panel_engine.clean_design(design)
    if not design["name"]:
        raise Problem("Give the plugin a name first.")
    if type(include_agents) is not bool:
        raise Problem("Choose if its panels can ask an agent.")
    parent = _made_folder(ctx)
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ctx.lock("made"):
        stage = Path(tempfile.mkdtemp(prefix=".making-", dir=parent))
        try:
            # The files decide the id, so a newer Create Plugin makes a new plugin from the same design.
            _write_plugin(ctx, stage, "generated-" + "0" * 24, design, include_agents)
            made_id = "generated-" + hashlib.sha256(files_sha256(stage).encode()).hexdigest()[:24]
            shutil.rmtree(stage)
            stage.mkdir(mode=0o700)
            _write_plugin(ctx, stage, made_id, design, include_agents)
            validate_manifest(stage, get_runtime_version())
            digest, folder = files_sha256(stage), parent / made_id
            if folder.is_symlink() or (folder.exists() and files_sha256(folder) != digest):
                raise Problem("This plugin was made before and its files were changed since. Give the new one another name.", 409)
            if not folder.exists():
                stage.rename(folder)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        receipt = {"id": made_id, "name": design["name"], "path": str(folder.resolve()), "filesSha256": digest,
                   "uses": _uses(design, include_agents)}
        path = Path(ctx.data) / "made.json"
        panel_engine.write_json(path, {**(panel_engine.read_json(path) or {}), made_id: receipt})
        return receipt


def make_router(ctx: Any) -> APIRouter:
    router = APIRouter()
    panel_engine.attach_design(router, ctx)
    panel_engine.attach_builder(router, ctx, panel_engine.attach_documents(router, ctx))

    @router.get("/made")
    def list_made_plugins():
        try:
            made = _made_plugins(ctx)
        except Problem as problem:
            raise HTTPException(status_code=problem.status, detail=str(problem)) from problem
        plugins = []
        for made_id, receipt in made.items():
            folder = _made_folder(ctx) / made_id
            try:
                pages = json.loads((folder / "design.json").read_text(encoding="utf-8"))["pages"]
                plugins.append({
                    "id": made_id, "name": receipt["name"], "pages": len(pages),
                    "panels": sum(not panel["hidden"] for page in pages for panel in page["panels"]),
                    "uses": receipt["uses"], "filesSha256": receipt["filesSha256"], "madeAt": folder.stat().st_mtime,
                })
            except (OSError, ValueError, KeyError, TypeError) as error:
                LOGGER.warning("Create Plugin left out an unreadable made plugin (%s)", type(error).__name__)
        return {"plugins": sorted(plugins, key=lambda plugin: plugin["madeAt"], reverse=True)}

    @router.get("/made/{made_id}")
    def open_made_plugin(made_id: str):
        from kollabor_plugins.packages import files_sha256

        try:
            receipt = _made_plugins(ctx).get(made_id)
            if receipt is None:
                raise Problem("This plugin was not made here.", 404)
            folder = _made_folder(ctx) / made_id
            if files_sha256(folder) != receipt["filesSha256"]:
                raise Problem("This plugin's files changed after it was made, so it cannot be edited here.", 409)
            design = panel_engine.clean_design(panel_engine.read_json(folder / "design.json"))
        except Problem as problem:
            raise HTTPException(status_code=problem.status, detail=str(problem)) from problem
        return {"id": made_id, "name": receipt["name"], "includeAgents": "agents" in receipt["uses"], "design": design}

    @router.post("/made")
    def make(body: dict[str, Any]):
        try:
            if set(body) != {"design", "includeAgents"}:
                raise Problem("This request is not in a form Kollab knows.")
            return make_plugin(ctx, body["design"], body["includeAgents"])
        except Problem as problem:
            raise HTTPException(status_code=problem.status, detail=str(problem)) from problem
        except (OSError, ValueError) as error:
            LOGGER.warning("Create Plugin could not make a plugin (%s: %s)", type(error).__name__, error)
            raise HTTPException(status_code=500, detail="The plugin could not be saved. Try again.") from error

    return router
