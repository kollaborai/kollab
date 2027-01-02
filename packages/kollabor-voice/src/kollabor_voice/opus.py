"""Sound made small for the way between two computers (#904): Opus, with PyAV, which comes along with livekit-agents.

Packed sound is a row of Opus packets of 20 ms, each with its length in two bytes before it.
"""

from __future__ import annotations

import struct

import av
import numpy as np

LENGTH = struct.Struct(">H")


class Packer:
    """Speech in float32, mono, 16000 or 24000 a second."""

    def __init__(self, rate: int, bits_a_second: int):
        self.codec = av.CodecContext.create("libopus", "w")
        self.codec.sample_rate, self.codec.layout, self.codec.format = rate, "mono", "s16"
        self.codec.bit_rate, self.codec.options = bits_a_second, {"application": "voip"}
        self.codec.open()
        self.rest, self.at = np.zeros(0, np.float32), 0

    def push(self, samples) -> bytes:
        """What is complete of it so far. The rest waits for the next sound."""
        step, packed = self.codec.frame_size, b""
        self.rest = np.concatenate((self.rest, samples))
        while len(self.rest) >= step:
            now, self.rest = self.rest[:step], self.rest[step:]
            whole = (np.clip(now, -1, 1) * 32767).astype(np.int16)
            frame = av.AudioFrame.from_ndarray(whole.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate, frame.pts = self.codec.sample_rate, self.at
            self.at += step
            packed += self._packets(frame)
        return packed

    def end(self) -> bytes:
        missing = -len(self.rest) % self.codec.frame_size
        return self.push(np.zeros(missing, np.float32)) + self._packets(None)

    def _packets(self, frame) -> bytes:
        return b"".join(LENGTH.pack(packet.size) + bytes(packet) for packet in self.codec.encode(frame))


class Unpacker:
    """Packed sound back to float32, mono, at any rate."""

    def __init__(self, rate: int):
        self.codec = av.CodecContext.create("libopus", "r")
        self.codec.sample_rate, self.codec.layout = 48000, "mono"  # what an Opus decoder speaks
        self.to_rate = av.AudioResampler(format="flt", layout="mono", rate=rate)

    def push(self, packed: bytes):
        """ValueError when it is not packed sound."""
        frames, at = [], 0
        try:
            while at < len(packed):
                (size,), at = LENGTH.unpack_from(packed, at), at + LENGTH.size
                if not 0 < size <= len(packed) - at:
                    raise ValueError("a packet is cut off")
                frames += self.codec.decode(av.Packet(packed[at : at + size]))
                at += size
            return self._samples(frames)
        except (av.FFmpegError, struct.error) as exc:
            raise ValueError("this is not packed sound") from exc

    def end(self):
        return self._samples([None])

    def _samples(self, frames):
        parts = [part.to_ndarray().reshape(-1) for frame in frames for part in self.to_rate.resample(frame)]
        return np.clip(np.concatenate(parts), -1, 1) if parts else np.zeros(0, np.float32)


def pack(samples, rate: int, bits_a_second: int) -> bytes:
    packer = Packer(rate, bits_a_second)
    return packer.push(samples) + packer.end()


def unpack(packed: bytes, rate: int):
    unpacker = Unpacker(rate)
    return np.concatenate((unpacker.push(packed), unpacker.end()))
