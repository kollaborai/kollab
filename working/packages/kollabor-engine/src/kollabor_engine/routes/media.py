"""Serve and list the images sent through the web UI (#1088).

A ref is opaque: the strict id shape is validated before the engine derives
any path from it, so request data never reaches the filesystem. Media lives
under this engine's project data dir (the same conversations dir the history
store reads), so both endpoints resolve one root. The same bearer-token auth
as every other engine route covers these reads.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query  # type: ignore[import-not-found]
from fastapi.responses import Response  # type: ignore[import-not-found]

from .. import media_store

router = APIRouter(prefix="/media", tags=["media"])


def _conversations_dir() -> Path:
    from kollabor_config.config_utils import get_project_data_dir

    return get_project_data_dir() / "conversations"


def workspace_scope(session: Any) -> tuple[Path, str] | None:
    """Where a session's daemon keeps its files: its workspace project folder, keyed by its
    conversation id (#1919). None for a remote session or one with no conversation yet."""
    where = getattr(session, "_disk_conversation_dir", None)
    directory = where() if callable(where) else None
    conversation_id = getattr(session, "conversation_id", "")
    if directory is None or not conversation_id:
        return None
    return Path(directory), conversation_id


def session_scopes(session_id: str, session: Any) -> list[tuple[Path, str]]:
    """Every (conversations dir, key) holding this session's files, the daemon's copy first.

    The engine also saves some sent images itself, in its own folder under the engine session id,
    so that scope stays. A daemon opened in another folder than the engine's writes elsewhere.
    """
    scopes = [(_conversations_dir(), session_id)]
    daemon = workspace_scope(session)
    return [daemon, *scopes] if daemon and daemon != scopes[0] else scopes


def _media_dirs() -> list[Path]:
    """The engine's folder and every live session's workspace folder: a bare ref names no session."""
    from ..server import get_session_registry

    directories = [_conversations_dir()]
    for session in list(get_session_registry().values()):
        scope = workspace_scope(session)
        if scope and scope[0] not in directories:
            directories.append(scope[0])
    return directories


@router.get("/{ref}")
async def get_media(ref: str, session_id: str | None = None) -> Response:
    if session_id is not None:
        try:
            media_store._safe_component(session_id)
        except media_store.MediaError:
            raise HTTPException(status_code=400, detail="Bad session id") from None
        payload, mime = await asyncio.to_thread(_open_session_media, ref, session_id)
    else:
        if not media_store.REF_RE.fullmatch(ref or ""):
            raise HTTPException(status_code=404, detail="Unknown media ref")
        payload, mime = await asyncio.to_thread(_open_unscoped_media, ref)
    return Response(
        content=payload,
        media_type=mime,
        headers={"Cache-Control": "immutable, max-age=31536000"},
    )


def _open_session_media(ref: str, session_id: str) -> tuple[bytes, str]:
    from ..server import get_session_registry

    matches = []
    for directory, key in session_scopes(
        session_id, get_session_registry().get(session_id)
    ):
        try:
            payload, mime = media_store.open_media(directory, ref, session_id=key)
            matches.append((payload, mime))
        except FileNotFoundError:
            continue
    if not matches:
        raise HTTPException(status_code=404, detail="Unknown media ref")
    return matches[0]


def _open_unscoped_media(ref: str) -> tuple[bytes, str]:
    matches = []
    for directory in _media_dirs():
        for path in (directory / "media").glob(f"*/{ref}.*"):
            try:
                payload, mime = media_store.open_media(
                    directory, ref, session_id=path.parent.name
                )
            except FileNotFoundError:
                continue
            matches.append((payload, mime))
    if not matches:
        raise HTTPException(status_code=404, detail="Unknown media ref")
    if len(set(matches)) > 1:
        raise HTTPException(
            status_code=409,
            detail="Ambiguous media ref; provide a session id",
        )
    return matches[0]


def _without_upload_mirrors(entries: list[dict]) -> list[dict]:
    """Drop the model-upload copy of a picture whose queue hand-off copy is listed (#1924).

    One send stores both copies of the same bytes. The same picture sent twice has two queue
    copies, so each matching upload cancels one queue copy; an unpaired upload stays listed.
    """
    queue_counts: dict[str, int] = {}
    upload_counts: dict[str, int] = {}
    for entry in entries:
        digest = entry.get("sha256")
        if not isinstance(digest, str):
            continue
        if entry.get("queue_request_id"):
            queue_counts[digest] = queue_counts.get(digest, 0) + 1
        elif entry.get("managed_upload_id"):
            upload_counts[digest] = upload_counts.get(digest, 0) + 1

    mirrors = {
        digest: min(count, upload_counts.get(digest, 0))
        for digest, count in queue_counts.items()
    }
    kept = []
    for entry in entries:
        digest = entry.get("sha256")
        if (
            isinstance(digest, str)
            and entry.get("managed_upload_id")
            and mirrors.get(digest, 0)
        ):
            mirrors[digest] -= 1
            continue
        kept.append(entry)
    return kept


@router.get("")
async def list_media(session_id: str = Query(...)) -> dict:
    try:
        media_store._safe_component(session_id)
    except media_store.MediaError:
        raise HTTPException(status_code=400, detail="Bad session id") from None
    media = await asyncio.to_thread(_list_session_media, session_id)
    return {
        "session_id": session_id,
        "media": _without_upload_mirrors(
            sorted(media.values(), key=lambda entry: entry.get("ts", 0))
        ),
    }


def _list_session_media(session_id: str) -> dict[str, dict]:
    from ..server import get_session_registry

    media: dict[str, dict] = {}
    for directory, key in session_scopes(
        session_id, get_session_registry().get(session_id)
    ):
        for entry in media_store.list_for(directory, key):
            media.setdefault(entry["ref"], entry)
    return media
