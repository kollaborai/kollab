"""A session's media folder always stays inside <conversations_dir>/media (#1919).

The engine now reads media from other workspaces' conversation folders, so the folder for one session
id is checked against its root instead of trusting the id's spelling alone (CodeQL py/path-injection).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from kollabor_engine import media_store


def test_a_session_folder_resolves_inside_the_media_root(tmp_path: Path) -> None:
    folder = media_store.session_media_dir(tmp_path / "conversations", "sess-1")

    assert folder == (tmp_path / "conversations" / "media" / "sess-1").resolve()


def test_a_session_folder_that_links_outside_the_media_root_is_refused(tmp_path: Path) -> None:
    media_root = tmp_path / "conversations" / "media"
    media_root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (media_root / "sess-1").symlink_to(outside, target_is_directory=True)

    with pytest.raises(media_store.MediaError):
        media_store.session_media_dir(tmp_path / "conversations", "sess-1")


@pytest.mark.parametrize("session_id", ["..", "a/b", "a\\b", ".", " "])
def test_an_unsafe_session_id_is_still_refused(tmp_path: Path, session_id: str) -> None:
    with pytest.raises(media_store.MediaError):
        media_store.session_media_dir(tmp_path / "conversations", session_id)
