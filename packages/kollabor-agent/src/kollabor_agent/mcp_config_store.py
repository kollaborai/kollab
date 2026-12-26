"""Shared cross-process lock for MCP configuration read-modify-write operations."""

import asyncio
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from kollabor_config.file_lock import locked_file

logger = logging.getLogger(__name__)


@contextmanager
def mcp_config_lock(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    with locked_file(directory / "mcp_settings.lock", "a+", private=True):
        yield


async def run_mcp_mutation(operation, *args, **kwargs):
    """Keep an already-started file mutation owned until it finishes on cancel."""
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        try:
            task.result()
        except Exception:
            logger.warning("MCP settings mutation failed during cancellation")
        raise
