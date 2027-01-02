"""The sound of a voiceprint reading, small enough for the network between two computers (#904)."""

import array
import math

import pytest
from kollabor_voice import adpcm


def speech(count):
    """Something as loud and uneven as a voice."""
    low = (4500 * math.sin(at / 9) * (1 + math.sin(at / 700)) for at in range(count))
    high = (2500 * math.sin(at / 2.7) * math.sin(at / 410) for at in range(count))
    return array.array("h", (round(a + b) for a, b in zip(low, high)))


def test_half_a_second_is_small_and_sounds_the_same():
    before = speech(8000)
    packed = adpcm.pack(before.tobytes())
    after = array.array("h", adpcm.unpack(packed))
    assert len(packed) == 4006 and len(after) == 8000
    noise = sum((a - b) ** 2 for a, b in zip(before, after))
    assert 10 * math.log10(sum(a * a for a in before) / noise) > 20


@pytest.mark.parametrize("count", [0, 1, 2, 3, 7999])
def test_every_length_comes_back(count):
    assert len(adpcm.unpack(adpcm.pack(speech(count).tobytes()))) == 2 * count


def test_the_loudest_sound_there_is():
    before = array.array("h", [32767, -32768] * 50)
    assert len(adpcm.unpack(adpcm.pack(before.tobytes()))) == 200


@pytest.mark.parametrize("junk", [b"x", b"12345", bytes(6) + b"abc", b"\xff" * 40])
def test_junk_is_refused(junk):
    with pytest.raises(ValueError):
        adpcm.unpack(junk)
