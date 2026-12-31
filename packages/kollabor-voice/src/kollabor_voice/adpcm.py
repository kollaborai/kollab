"""A quarter of the bytes for 16-bit speech, with nothing but Python: IMA ADPCM, 4 bits a sample.

A reading for Only My Voice goes to another computer in half seconds (#904). The engine that sends them has no Opus, and
the network has no room for them as they are. Each piece starts anew, with its first sample.
"""

from __future__ import annotations

import array
import itertools
import struct

START = struct.Struct("<Ih")  # how many samples, and the first one

STEPS = [7]
while STEPS[-1] < 32767:
    STEPS.append(min(32767, max(STEPS[-1] + 1, round(STEPS[-1] * 1.1))))
NEXT = (-1, -1, -1, -1, 2, 4, 6, 8)


def _follow(value: int, at: int, code: int) -> tuple[int, int]:
    """The sample that this code stands for, and the step that comes after it."""
    step = STEPS[at]
    change = step * (2 * (code & 7) + 1) // 8
    value = max(-32768, min(32767, value - change if code & 8 else value + change))
    return value, max(0, min(len(STEPS) - 1, at + NEXT[code & 7]))


def pack(pcm: bytes) -> bytes:
    """`pcm`: 16-bit little-endian, mono."""
    samples = array.array("h", pcm[: len(pcm) // 2 * 2])
    if not samples:
        return b""
    value, at, codes = samples[0], 0, []
    for sample in samples:
        apart = sample - value
        code = min(7, abs(apart) * 4 // STEPS[at]) | (8 if apart < 0 else 0)
        codes.append(code)
        value, at = _follow(value, at, code)
    pairs = itertools.zip_longest(codes[::2], codes[1::2], fillvalue=0)
    return START.pack(len(samples), samples[0]) + bytes(low | high << 4 for low, high in pairs)


def unpack(packed: bytes) -> bytes:
    """ValueError when it is something else."""
    if not packed:
        return b""
    if len(packed) < START.size:
        raise ValueError("this is not packed sound")
    count, value = START.unpack_from(packed)
    codes = [half for byte in packed[START.size :] for half in (byte & 15, byte >> 4)]
    if not 0 <= len(codes) - count <= 1:
        raise ValueError("this is not packed sound")
    at, samples = 0, array.array("h")
    for code in codes[:count]:
        value, at = _follow(value, at, code)
        samples.append(value)
    return samples.tobytes()
