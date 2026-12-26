"""VibeVoice can leave its sentence and read out the recording that its voice was made from (#3702)."""

import queue
import subprocess
import sys
import threading
from contextlib import closing, nullcontext
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
from kollabor_voice.speech import VibeVoiceWorker
from kollabor_voice.speech_cache import SpeechCache
from kollabor_voice.vibevoice_worker import Engine

RATE, STEP = 24000, 3200  # one step of the model is 3,200 samples
RECORDING = 20  # steps and words of the recording that the model holds before a sentence begins
SENTENCE = "The cart adds up every price."


class Tensor(np.ndarray):
    """The little of a torch tensor that the worker uses."""

    def float(self):
        return self

    cpu = detach = float

    def numpy(self):
        return np.asarray(self)

    def numel(self):
        return self.size


def tensor(numbers):
    return np.asarray(numbers, "f4").view(Tensor)


class Streamer:
    def __init__(self, batch_size):
        self.sounds = queue.Queue()

    def put(self, sounds, which):
        self.sounds.put(sounds[0].detach().cpu())

    def end(self):
        self.sounds.put(None)

    def get_stream(self, _index):
        while (sound := self.sounds.get()) is not None:
            yield sound


class Module:
    """Calls its forward hooks, as torch does."""

    def __init__(self):
        self.hooks = {}

    def register_forward_hook(self, hook, with_kwargs=False):
        self.hooks[id(hook)] = (hook, with_kwargs)
        return SimpleNamespace(remove=lambda: self.hooks.pop(id(hook), None))

    def run(self, made, **named):
        for hook, with_kwargs in list(self.hooks.values()):
            hook(self, (), named, made) if with_kwargs else hook(self, (), made)


class Attention(Module):
    """The layer whose first head points at the word that is said. It has a key for each place. What it asks at a step
    fits the key of the word it looks at, once it is turned by its own place (RoPE)."""

    TURNS = 1 / 100 ** (np.arange(32) / 32)

    def __init__(self):
        super().__init__()
        self.q_proj, self.keys = Module(), [self._key(0)] * RECORDING

    @staticmethod
    def _key(number):
        return 10 * np.eye(64, dtype="f4")[number]

    def goes_in(self, words):
        """The next words of the sentence. The recording has key 0, the words have 1, 2 and so on."""
        first = 1 + sum(1 for key in self.keys if key[1:].any())
        self.keys += [self._key(first + word) for word in range(words)]
        self._step(self.keys, np.zeros(64))

    def says(self, word, on):
        """A step of the sound. So much of the look is on `word`, the rest is on the recording."""
        self.keys.append(np.zeros(64, "f4"))
        asks = np.zeros(64)
        asks[0], asks[1 + word] = 0.8 * (30 + np.log([(1 - on) / RECORDING, on]))
        self._step(self.keys, asks)
        self._step([np.ones(64, "f4")] * (len(self.keys) - RECORDING), np.ones(64))  # the pass that has no text

    def _step(self, keys, asks):
        turned = (asks[:32] + 1j * asks[32:]) * np.exp(-1j * (len(keys) - 1) * self.TURNS)
        self.q_proj.run(tensor([[np.concatenate([turned.real, turned.imag])]]))
        cache = [None] * 11 + [tensor([[keys, keys]])]
        self.run(None, past_key_value=SimpleNamespace(key_cache=cache))


def reads(steps, first, last):
    """It says these words in so many steps, with the finger on them."""
    return [(0.999, first + step * (last + 1 - first) // steps) for step in range(steps)]


def strays(steps, word=0):
    """It says something else. The finger left at this word."""
    return [(0.1, word)] * steps


@pytest.fixture
def say(monkeypatch):
    """The real Engine with a stand-in model. A try is what the finger does at each step of the sound. The sound of the
    first try is all 1, of the second all 2. Returns the sound that comes out, step by step. `say.steps` tells how many
    steps each try took, `say.texts` what it was given."""
    module = ModuleType("vibevoice.modular.streamer")
    module.AudioStreamer = Streamer
    for name in ("vibevoice", "vibevoice.modular"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, module.__name__, module)

    def run(tokens, *tries, layers=20, at_once=None):
        """With `at_once`, that step of the first try has to come out before the model goes on."""
        left, sounds, came = list(enumerate(tries, 1)), [], threading.Semaphore(0)
        layer, others = Attention(), [SimpleNamespace(self_attn=None)] * (layers - 1)

        def generate(*, audio_streamer, stop_check_fn, tts_text_ids, show_progress_bar=True, **_):
            if show_progress_bar:
                print("3%|▎         | 233/8192", file=sys.stderr)
            number, looks = left.pop(0)
            run.steps.append(0)
            layer.keys, words = layer.keys[:RECORDING], 0
            for step, (on, word) in enumerate(looks):
                if stop_check_fn():
                    return
                if step % 6 == 0 and words < tokens:  # the next five words, or what is left of them
                    more = min(5, tokens - words)
                    words += more
                    layer.goes_in(more)
                audio_streamer.put(tensor(np.full((1, 1, STEP), number)), [0])
                run.steps[-1] += 1
                if step == at_once:
                    for _ in range(step + 1):
                        assert came.acquire(timeout=10), "the sound is held back"
                assert word < words, "the finger cannot point at what is not there yet"
                layer.says(word, on)

        run.steps, run.texts = [], []
        engine = Engine.__new__(Engine)
        engine.rate, engine.device, engine.cfg = RATE, "cpu", 1.5
        engine.prompt = {"tts_lm": {"last_hidden_state": SimpleNamespace(shape=(1, RECORDING, 896))}}
        engine.torch = SimpleNamespace(
            is_tensor=lambda _: False, inference_mode=nullcontext, cat=lambda parts: tensor(np.concatenate(parts))
        )
        speaks = SimpleNamespace(
            layers=[*others[:11], SimpleNamespace(self_attn=layer), *others[11:]],
            rotary_emb=SimpleNamespace(inv_freq=tensor(layer.TURNS)),
        )
        engine.model = SimpleNamespace(generate=generate, model=SimpleNamespace(tts_language_model=speaks))

        def process(*, text, **_):
            run.texts.append(text)
            return {"tts_text_ids": SimpleNamespace(shape=(1, tokens))}

        engine.processor = SimpleNamespace(tokenizer=None, process_input_with_cached_prompt=process)

        def emit(sound):
            sounds.append(int(sound[0]))
            came.release()

        engine.stream(SENTENCE, emit)
        assert not left, "each try was needed"
        assert not layer.hooks and not layer.q_proj.hooks, "nothing watches once the sentence is over"
        return sounds

    return run


def test_nobody_hears_the_recording(say):
    said = say(13, strays(130), reads(30, 0, 12))
    assert said == [1, 0] + [2] * 30  # a first step that is still silent, a short pause, the whole sentence
    assert say.steps == [6, 30]  # it took less than a second to notice
    # The word in front keeps it from being pulled over once more: it does not begin like the recording now.
    assert say.texts == [SENTENCE, f"Sorry, {SENTENCE}"]


def test_the_log_tells_of_the_new_start_and_of_nothing_else(say, capsys):
    """What the worker writes to stderr goes to the voice's log. The model's progress bar filled it, 4 KB a sentence."""
    say(13, strays(130), reads(30, 0, 12))
    assert capsys.readouterr().err == "VibeVoice left its sentence, and starts it again\n"


def test_it_starts_again_when_it_leaves_in_the_middle(say):
    said = say(13, reads(9, 0, 3) + strays(120, 3), reads(30, 0, 12))
    assert said == [1] * 10 + [0] + [2] * 30
    assert say.steps == [14, 30]  # the last step on the text still counts


def test_it_starts_again_when_it_ends_before_the_sentence_does(say):
    """It began like the recording and took over its next words, which were the last ones there."""
    said = say(8, reads(9, 0, 3) + strays(3, 3), reads(18, 0, 7))
    assert said == [1] * 10 + [0] + [2] * 18


def test_a_word_that_is_not_said_at_all_is_said_again(say):
    assert say(2, reads(1, 0, 0), reads(8, 0, 1)) == [1, 0] + [2] * 8


def test_a_short_look_away_changes_nothing(say):
    assert say(13, reads(8, 0, 3) + strays(3, 3) + reads(19, 4, 12)) == [1] * 30


def test_a_sentence_that_rests_after_its_last_word_is_not_said_again(say):
    assert say(7, reads(15, 0, 6) + strays(6, 6)) == [1] * 21


def test_it_starts_again_when_it_goes_on_after_the_last_word(say):
    said = say(7, reads(15, 0, 6) + strays(99, 6), reads(18, 0, 6))
    assert said == [1] * 23 + [0] + [2] * 18


def test_the_last_words_are_not_held_back(say):
    """There the finger may leave: nothing is left to point at. A sound that waits would make a gap in the word."""
    assert say(7, reads(15, 0, 6) + strays(3, 6), at_once=17) == [1] * 18


@pytest.mark.parametrize("tokens", [1, 2, 5, 6, 11, 16])
def test_the_text_itself_is_no_step_of_the_sound(say, tokens):
    """A last part of a single word goes in like a step of the sound, and there nothing points at the sentence."""
    assert say(tokens, reads(32, 0, tokens - 1)) == [1] * 32


def test_a_last_part_of_one_word_is_not_one_look_more(say):
    assert say(6, reads(4, 0, 3) + strays(4, 3) + reads(10, 4, 5)) == [1] * 18


def test_the_last_try_is_heard_and_ends(say):
    """If the finger should ever be wrong about a sentence, all of it is said nevertheless."""
    assert say(8, strays(99), strays(99), strays(20)) == [1, 0, 2, 0] + [3] * 20
    # A sentence of 8 can take 7.3 seconds, which are 54 steps. What is longer is the recording once more.
    assert say(8, strays(99), strays(99), strays(99)) == [1, 0, 2, 0] + [3] * 54


def test_a_model_with_other_layers_speaks_unwatched(say):
    assert say(8, strays(20), layers=24) == [1] * 20


# Reads a request and answers it with two sounds and the end, all in one go.
AT_ONCE = """
import base64, json, struct, sys
for line in sys.stdin:
    mine = {"id": json.loads(line)["id"]}
    sounds = [{**mine, "chunk": base64.b64encode(struct.pack("<2f", n, n)).decode()} for n in (1, 2)]
    sys.stdout.write("".join(json.dumps(it) + "\\n" for it in [*sounds, {**mine, "ok": True, "done": True}]))
    sys.stdout.flush()
"""


def test_sounds_that_come_together_are_all_heard():
    worker = VibeVoiceWorker.__new__(VibeVoiceWorker)
    worker.process = subprocess.Popen(
        [sys.executable, "-c", AT_ONCE], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    with closing(worker):
        for _ in range(2):
            assert [sound.tolist() for sound in worker.stream("Done.", timeout=20)] == [[1, 1], [2, 2]]


def test_a_line_that_was_started_again_is_not_kept(tmp_path):
    """The lines that voice says itself are kept and played again. One with a false start should not be."""
    cache = SpeechCache(tmp_path)
    sound, pause = np.ones(STEP, "<f4"), np.zeros(RATE // 3, "<f4")
    cache.store("again", [(sound, RATE), (pause, RATE), (sound, RATE)])
    cache.store("clean", [(sound, RATE), (sound, RATE)])
    assert cache.load("again") is None
    assert cache.load("clean")
