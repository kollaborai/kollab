"""A person's own VibeVoice voice is a .pt file, and that is a pickle: loading one can run any code in it (#3638).

So only the pieces that a voice is made of are let in. The worker gives this module to torch.load as its pickle module.
"""

from __future__ import annotations

import pickle
import zipfile
from collections import OrderedDict
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024  # the voices that come with VibeVoice have 2 to 5 MB
NOT_A_VOICE = "This file is not a VibeVoice voice."
PARTS = ("lm", "tts_lm", "neg_lm", "neg_tts_lm")  # what the model heard of the voice, and the same without one
WIDTH = 896  # of VibeVoice Realtime 0.5B, the model that Kollab speaks with
PIECES = {
    "collections OrderedDict",
    "torch BFloat16Storage",
    "torch FloatStorage",
    "torch HalfStorage",
    "torch._utils _rebuild_tensor_v2",
    "transformers.cache_utils DynamicCache",
    "transformers.modeling_outputs BaseModelOutputWithPast",
}


class Unpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if f"{module} {name}" not in PIECES:
            raise pickle.UnpicklingError(f"{module}.{name} does not belong in a voice")
        return self.piece(module, name)

    def piece(self, module, name):
        return super().find_class(module, name)


class _Look(Unpickler):
    """Reads a voice with a stand-in for each piece: nothing of the file runs, and torch is not needed."""

    def piece(self, module, name):
        return _shape if name == "_rebuild_tensor_v2" else _StandIn

    def persistent_load(self, _):
        return None


class _StandIn(OrderedDict):
    def __init__(self, *_):
        super().__init__()

    def __setstate__(self, _):
        pass


def _shape(_storage, _offset, size, *_):
    return size


def check(path: Path) -> None:
    """Raise a ValueError unless the file is a voice that Kollab can speak with."""
    try:
        with zipfile.ZipFile(path) as file:
            [script] = [name for name in file.namelist() if name.endswith("/data.pkl")]
            fits = sum(item.file_size for item in file.infolist()) <= MAX_BYTES
            voice = _Look(file.open(script)).load() if fits else {}
        fits = all(voice[part]["last_hidden_state"][-1] == WIDTH for part in PARTS)
    except Exception as exc:  # a file can be broken in any way
        raise ValueError(NOT_A_VOICE) from exc
    if not fits:
        raise ValueError(NOT_A_VOICE)
