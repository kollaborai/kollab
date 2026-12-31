"""Verified, resumable model cache. One process at a time writes a model; the others wait for it."""

from __future__ import annotations

import errno
import hashlib
import http.client
import logging
import os
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import file_lock
from .control import manifest

logger = logging.getLogger(__name__)

# Seconds before each new try after a dropped connection. Every new byte starts the row again.
RETRY_PAUSES = (1, 2, 5, 10, 20, 30)
DISK_FULL = "The disk of this computer is full. Make room, then try again."
DROPPED = "The internet connection dropped. What is downloaded is kept: try again to go on."


class Damaged(RuntimeError):
    """The bytes are not the pinned file's."""


def same_size(path: Path, item: dict) -> bool:
    return path.is_file() and path.stat().st_size == item["size"]


def verified(path: Path, item: dict) -> bool:
    if not same_size(path, item):
        return False
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() == item["sha256"]


def partial_of(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".part")


def kept(path: Path, item: dict, here=verified) -> int:
    """How many bytes of the file are here, or of its partial download. `here` says whether this is the file."""
    if here(path, item):
        return item["size"]
    partial = partial_of(path)
    return min(partial.stat().st_size, item["size"]) if partial.is_file() else 0


def download(url: str, destination: Path, item: dict, progress, secret_headers=None) -> None:
    """Resume only when the server honors the exact requested byte range.

    ``secret_headers`` go to this URL alone, never to the address it redirects to.
    """
    partial = partial_of(destination)
    offset = partial.stat().st_size if partial.exists() else 0
    if offset >= item["size"]:
        if verified(partial, item):
            partial.replace(destination)
            return
        offset = 0
    headers = {"User-Agent": "Kollab-Voice/1"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, headers=headers)
    for name, value in (secret_headers or {}).items():
        request.add_unredirected_header(name, value)
    with urllib.request.urlopen(request, timeout=30) as response:
        resumed = offset and response.status == 206
        if resumed and not response.headers.get("Content-Range", "").startswith(
            f"bytes {offset}-"
        ):
            raise RuntimeError("Download returned the wrong byte range")
        if not resumed:
            offset = 0
        with partial.open("ab" if resumed else "wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)
                offset += len(chunk)
                if offset > item["size"]:
                    raise RuntimeError(f"Unexpected size for {item['name']}")
                progress(offset, item["size"])
    if offset < item["size"]:
        raise ConnectionError(f"The connection closed {item['size'] - offset} bytes before the end of {item['name']}")
    if not verified(partial, item):
        # Keep the previous published model intact. A corrupt partial can restart.
        raise Damaged(f"Checksum mismatch for {item['name']}")
    partial.replace(destination)


def download_patiently(url: str, destination: Path, item: dict, progress) -> None:
    """download, and again from the same byte when the connection drops. Errors are for the person to read."""
    pauses, seen, damaged = iter(RETRY_PAUSES), kept(destination, item), False
    while True:
        try:
            return download(url, destination, item, progress)
        except Damaged:
            if damaged:
                raise
            damaged = True  # an earlier, broken download may have left the first bytes: once from the start
            partial_of(destination).unlink(missing_ok=True)
            continue
        except (OSError, http.client.HTTPException) as exc:  # URLError and time-outs are OSErrors
            logger.warning("%s: %s", item["name"], exc)
            if getattr(exc, "errno", None) == errno.ENOSPC:
                raise RuntimeError(DISK_FULL) from exc
            now = kept(destination, item)
            if now > seen:
                pauses, seen = iter(RETRY_PAUSES), now
            code = exc.code if isinstance(exc, urllib.error.HTTPError) else None  # the server answered, with a no
            final = code is not None and code < 500 and code not in (408, 429)
            pause = None if final else next(pauses, None)
            if pause is None:
                raise RuntimeError(
                    f"Kollab could not download a part of voice ({code}). Try again later."
                    if code
                    else DROPPED
                ) from exc
            time.sleep(pause)


def hub_folder() -> Path:
    """Where Hugging Face tools keep their downloads."""
    if folder := os.environ.get("HF_HUB_CACHE"):
        return Path(folder).expanduser()
    return Path(os.environ.get("HF_HOME") or "~/.cache/huggingface").expanduser() / "hub"


def shared_copy(bundle: dict, item: dict, here=verified) -> Path | None:
    """The copy of the file that Hugging Face tools left here."""
    if not bundle.get("hf_cache"):
        return None
    path = hub_folder() / bundle["hf_cache"] / item["name"]
    return path if here(path, item) else None


def reuse(source: Path, path: Path, item: dict) -> bool:
    """Take a file that is on this computer already, after checking that it is the pinned one."""
    if not verified(source, item):
        return False
    partial = partial_of(path)
    partial.unlink(missing_ok=True)
    try:
        os.link(source.resolve(), partial)  # the same bytes on the disk, not a second copy
    except OSError:
        shutil.copyfile(source, partial)
    partial.replace(path)
    return True


def ensure_models(root: Path, progress, bundles=None) -> dict[str, Path]:
    return {
        key: ensure_model(root, progress, key, bundle) for key, bundle in (bundles or manifest()["bundles"]).items()
    }


def ensure_model(root: Path, progress, key: str, bundle: dict) -> Path:
    target = root / "models" / key / bundle["revision"]
    target.mkdir(parents=True, exist_ok=True)
    with file_lock.locked_file(root / "models" / f"{key}.lock"):
        for item in bundle["files"]:
            path = target / item["name"]
            path.parent.mkdir(parents=True, exist_ok=True)
            progress(state="checking", detail=f"Verifying {key} / {item['name']}")
            if verified(path, item):
                continue
            # Reuse old downloaded base weights only after verifying identity.
            legacy = (
                Path.home()
                / ".kollab/projects/default/voice/models/stt-base/main"
                / item["name"]
            )
            if key == "whisper-base" and reuse(legacy, path, item):
                continue
            if (shared := shared_copy(bundle, item)) and reuse(shared, path, item):
                continue
            if not bundle["base_url"]:
                # Not published yet: files placed by hand are the only source.
                raise RuntimeError(
                    f"{key} has no download source yet; place its verified "
                    f"{item['name']} in {target}"
                )
            download_patiently(
                bundle["base_url"] + item["name"],
                path,
                item,
                lambda done, total, item=item: progress(
                    state="downloading",
                    detail=f"{key} / {item['name']}",
                    downloaded=done,
                    total=total,
                ),
            )
    return target
