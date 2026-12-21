"""The Gallery lists one entry per sent image (#1924).

One send stores the queue hand-off copy and, seconds later, the model-upload copy of the same bytes.
Both sit in the media index; the list the Gallery and viewer read must not show the picture twice.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.media_store import (
    bind_queue_handoff,
    save,
    save_managed_upload_media,
    save_queue_handoff_media,
)
from kollabor_engine.server import create_app

from kollabor_config.config_utils import get_project_data_dir

# A real 1x1 PNG: queue handoff storage checks image bytes.
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360f8cfc0f01f0005000201a5f645400000000049454e44ae426082"
)
DATA_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode()
SESSION = "s-once"


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as ac:
        yield ac


def conversations_dir() -> Path:
    return get_project_data_dir() / "conversations"


def send(request_id: str, upload_id: str) -> tuple[str, str]:
    """One send of the picture: the queue copy, then the model-upload copy. Returns both refs."""
    folder = conversations_dir()
    refs = save_queue_handoff_media(
        folder, SESSION, request_id=request_id, attachments=((f"att-{request_id}", "image/png", TINY_PNG),)
    )
    bind_queue_handoff(
        folder, SESSION, request_id=request_id, history_row_uuid=f"row-{request_id}", source_media_refs=refs
    )
    upload = save_managed_upload_media(folder, SESSION, upload_id, DATA_URL)
    return refs[0][1], upload.ref


async def listed(client: AsyncClient) -> list[str]:
    response = await client.get("/media", params={"session_id": SESSION})
    assert response.status_code == 200
    return [entry["ref"] for entry in response.json()["media"]]


async def test_one_send_lists_one_image(client: AsyncClient) -> None:
    queue_ref, _upload_ref = send("req-1", "img_" + "a" * 32)

    assert await listed(client) == [queue_ref]


async def test_the_same_picture_sent_twice_lists_twice(client: AsyncClient) -> None:
    first, _ = send("req-1", "img_" + "a" * 32)
    second, _ = send("req-2", "img_" + "b" * 32)

    assert await listed(client) == [first, second]


async def test_an_upload_copy_with_no_queue_copy_stays_listed(client: AsyncClient) -> None:
    upload = save_managed_upload_media(conversations_dir(), SESSION, "img_" + "c" * 32, DATA_URL)

    assert await listed(client) == [upload.ref]


async def test_a_plain_saved_image_is_not_mistaken_for_a_mirror(client: AsyncClient) -> None:
    queue_ref, _upload_ref = send("req-1", "img_" + "a" * 32)
    plain = save(conversations_dir(), SESSION, DATA_URL).ref

    assert await listed(client) == [queue_ref, plain]
