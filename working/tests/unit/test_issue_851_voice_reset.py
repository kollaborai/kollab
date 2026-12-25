"""Voice cuts remain bound to their starting session across resets (#851)."""

import json

import pytest

from kollabor_ai.conversation_logger import KollaborConversationLogger


@pytest.mark.asyncio
async def test_reset_during_voice_cut_keeps_mapping_in_original_session(tmp_path, monkeypatch):
    first = KollaborConversationLogger(tmp_path)
    second = KollaborConversationLogger(tmp_path)
    second.reset_session(first.session_id)
    old_file = first.session_file
    root = await first.log_user_message("hello")
    voice = await first.log_assistant_message("reply", root, voice_turn_id="turn")
    build = first._rewrite_voice_turn

    def reset_during_cut(*args):
        cut = build(*args)
        first.reset_session("new-session")
        return cut

    monkeypatch.setattr(first, "_rewrite_voice_turn", reset_during_cut)
    assert await first.rewrite_voice_turn("turn", 1, {0: None}) == {voice: root}
    assert json.loads(old_file.with_suffix(".reparent").read_text()) == {voice: root}
    assert not first.session_file.with_suffix(".reparent").exists()
    assert first._reparent == {}

    child = await second.log_user_message("later", parent_uuid=voice)
    rows = [json.loads(line) for line in old_file.read_text().splitlines()]
    by_uuid = {row.get("uuid"): row for row in rows}
    assert voice not in by_uuid
    assert by_uuid[child]["parentUuid"] == root


@pytest.mark.asyncio
async def test_reset_during_failed_cut_rolls_back_original_sidecar(tmp_path, monkeypatch):
    import os

    first = KollaborConversationLogger(tmp_path)
    old_file = first.session_file
    root = await first.log_user_message("hello")
    voice = await first.log_assistant_message("reply", root, voice_turn_id="turn")
    old_sidecar = old_file.with_suffix(".reparent")
    old_sidecar.write_text(json.dumps({"earlier": root}))
    build = first._rewrite_voice_turn
    replace = os.replace

    def reset_during_cut(*args):
        cut = build(*args)
        first.reset_session("new-session")
        return cut

    def fail_transcript_swap(source, destination):
        if destination == old_file:
            raise OSError("transcript swap failed")
        return replace(source, destination)

    monkeypatch.setattr(first, "_rewrite_voice_turn", reset_during_cut)
    monkeypatch.setattr(os, "replace", fail_transcript_swap)
    with pytest.raises(OSError, match="transcript swap failed"):
        await first.rewrite_voice_turn("turn", 1, {0: None})
    assert json.loads(old_sidecar.read_text()) == {"earlier": root}
    assert not first.session_file.with_suffix(".reparent").exists()
    assert first._reparent == {}
    rows = [json.loads(line) for line in old_file.read_text().splitlines()]
    assert voice in {row.get("uuid") for row in rows}
