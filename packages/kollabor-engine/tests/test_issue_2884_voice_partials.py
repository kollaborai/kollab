"""Voice turns tolerate repeated timed interim transcripts."""

from kollabor_engine import voice_control

from test_voice_livekit_runtime import rig as rig
from test_voice_livekit_runtime import test_full_voice_turn as full_voice_turn


async def test_voice_turn_with_timed_partial_after_every_token(rig, monkeypatch):
    monkeypatch.setattr(voice_control, "PARTIAL_INTERVAL_S", 0)
    await full_voice_turn(rig)
