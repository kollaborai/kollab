"""Room audio must honor the same speaker gate as device capture."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from kollabor_voice.speaker import model_id, save_voiceprint
from test_speaker_gate import USER, Voices
from test_speech_adapter import BINDING, mic, run, service, with_room  # noqa: F401


class Segments:
    def __init__(self):
        self.count = 0
        self.active = False

    def feed(self, audio, started):
        self.count += 1
        samples = np.zeros(32000, dtype=np.float32)
        samples[0] = 1 if self.count % 2 else -1
        return [SimpleNamespace(audio=samples, started_at=started, ended_at=started + 2, final=True)]

    def flush(self):
        return None


@pytest.mark.parametrize("enabled", [True, False])
def test_room_filters_other_speaker_and_reports_omission(service, enabled):  # noqa: F811
    save_voiceprint(service.root, model_id(), USER, 30, 5)
    service.gate.reload()
    service.gate.model = Voices()
    (service.root / "preferences.json").write_text(json.dumps({"speaker_gate": enabled}))
    service.segmenter_factory = Segments

    async def scenario(adapter):
        return [event async for event in adapter.transcribe(BINDING, mic(2))]

    events = run(with_room(service, scenario))
    assert sum(event.kind == "transcript" for event in events) == (1 if enabled else 2)
    assert sum(event.kind == "speaker_rejected" for event in events) == (1 if enabled else 0)
