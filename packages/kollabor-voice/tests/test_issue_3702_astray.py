"""VibeVoice can leave its sentence and read out the recording that its voice was made from (#3702)."""

import queue
import sys
from contextlib import nullcontext
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
from kollabor_voice.vibevoice_worker import Engine

RATE, STEP = 24000, 3200  # the model makes 3,200 samples at a time
ENDLESS = None


class Sound:
    def __init__(self, value):
        self.value = value

    def float(self):
        return self

    def numpy(self):
        return np.full(STEP, self.value, "<f4")


class Streamer:
    def __init__(self, batch_size):
        self.sounds = queue.Queue()

    def end(self):
        self.sounds.put(None)

    def get_stream(self, _index):
        yield from iter(self.sounds.get, None)


@pytest.fixture
def say(monkeypatch):
    """The real Engine with a model that takes so many steps for each of its tries. Returns the sound."""
    module = ModuleType("vibevoice.modular.streamer")
    module.AudioStreamer = Streamer
    for name in ("vibevoice", "vibevoice.modular"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, module.__name__, module)

    def run(tokens, *tries):
        left = list(enumerate(tries, 1))

        def generate(*, audio_streamer, stop_check_fn, **_):
            number, steps = left.pop(0)
            while not stop_check_fn() and steps != 0:
                audio_streamer.sounds.put(Sound(number))
                steps = steps and steps - 1

        engine = Engine.__new__(Engine)
        engine.rate, engine.device, engine.cfg, engine.prompt = RATE, "cpu", 1.5, {}
        engine.torch = SimpleNamespace(is_tensor=lambda _: False, inference_mode=nullcontext)
        engine.model = SimpleNamespace(generate=generate)
        words = SimpleNamespace(shape=(1, tokens))
        engine.processor = SimpleNamespace(
            tokenizer=None, process_input_with_cached_prompt=lambda **_: {"tts_text_ids": words}
        )
        sounds = []
        engine.stream("The cart adds up every price.", sounds.append)
        assert not left, "each try was needed"
        return np.concatenate(sounds)

    return run


def test_it_stops_and_says_the_sentence_after_all(say):
    sound = say(10, ENDLESS, 30)
    astray, again = sound[sound == 1], sound[sound == 2]
    assert len(astray) < 9 * RATE
    assert len(again) == 30 * STEP and (sound[-len(again) :] == 2).all(), "the whole sentence, at the end"
    assert RATE / 5 < (sound == 0).sum() < RATE / 2, "a short pause between them"


# The longest that VibeVoice took for so many tokens, of 79 very different lines: "WWW.", "example.com slash docs slash
# setup", "Extraordinarily complicated internationalization." and sentences of common length.
@pytest.mark.parametrize("tokens, steps", [(2, 18), (4, 18), (7, 36), (10, 36), (13, 42), (40, 140)])
def test_a_sentence_that_takes_its_time_is_said_once(say, tokens, steps):
    sound = say(tokens, steps)
    assert len(sound) == steps * STEP and (sound == 1).all()


def test_a_very_slow_voice_gets_to_its_end(say):
    sound = say(10, 80, 80)
    assert (sound == 2).sum() == 80 * STEP


def test_no_sound_goes_on_for_ever(say):
    with pytest.raises(RuntimeError, match="invalid waveform"):
        say(10, ENDLESS, ENDLESS)
