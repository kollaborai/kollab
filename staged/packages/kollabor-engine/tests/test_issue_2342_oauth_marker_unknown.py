"""Unreadable OAuth login markers do not certify sign-in status (#2342)."""

from __future__ import annotations

from pathlib import Path

import pytest

from kollabor_ai import LLMProfile


@pytest.mark.parametrize("failure", ["invalid-json", "invalid-shape", "read-error"])
def test_unreadable_or_malformed_oauth_marker_is_unknown(
    failure, monkeypatch, tmp_path
):
    from kollabor_engine.routes.profiles import _redacted_profile_dict

    import kollabor_ai.oauth.token_storage as token_storage

    oauth_dir = tmp_path / "oauth"
    oauth_dir.mkdir()
    marker = oauth_dir / "openai.json"
    marker.write_text(
        "{corrupt" if failure == "invalid-json" else "[]", encoding="utf-8"
    )
    monkeypatch.setattr(token_storage, "get_config_directory_candidates", lambda: [tmp_path])

    if failure == "read-error":
        original_read_text = Path.read_text

        def fail_marker_read(path, *args, **kwargs):
            if path == marker:
                raise OSError("marker read failed")
            return original_read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", fail_marker_read)

    profile = LLMProfile(
        name="openai-oauth",
        provider="openai_responses",
        auth_type="oauth",
        model="gpt",
    )
    response = _redacted_profile_dict(profile)

    assert "sign_in_status" not in response
