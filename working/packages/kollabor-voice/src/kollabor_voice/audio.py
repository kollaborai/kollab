"""Streaming Silero segmentation and real local model adapters.

Imported only by the device service after isolated support is ready.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = 512


@dataclass
class AudioSegment:
    audio: np.ndarray
    started_at: float
    ended_at: float
    final: bool = True


class StreamingVad:
    def __init__(self):
        from faster_whisper.vad import get_vad_model

        self.session = get_vad_model().session
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros_like(self.h)
        self.context = np.zeros(64, dtype=np.float32)

    def __call__(self, samples):
        output, self.h, self.c = self.session.run(
            None,
            {
                "input": np.concatenate((self.context, samples))[None, :],
                "h": self.h,
                "c": self.c,
            },
        )
        self.context = samples[-64:]
        return float(output.reshape(-1)[0]) >= 0.5


class SpeechSegmenter:
    """700ms endpoint, 8s cap, one copy of a 320ms preroll."""

    def __init__(self, detector=None):
        self.detector = detector if detector is not None else StreamingVad()
        self.pending = np.empty(0, dtype=np.float32)
        self.preroll = deque(maxlen=10)
        self.active = []
        self.silent_samples = 0
        self.position = 0
        self.origin = None
        self.start = 0

    def feed(self, audio, started_at) -> list[AudioSegment]:
        if self.origin is None:
            self.origin = started_at
        self.pending = np.concatenate((self.pending, audio))
        results = []
        while len(self.pending) >= BLOCK:
            block, self.pending = self.pending[:BLOCK], self.pending[BLOCK:]
            speech = self.detector(block)
            if not self.active:
                if speech:
                    self.start = self.position - len(self.preroll) * BLOCK
                    self.active = list(self.preroll)
                    self.preroll.clear()
                    self.silent_samples = 0
                else:
                    self.preroll.append(block)
            if self.active or speech:
                self.active.append(block)
                self.silent_samples = 0 if speech else self.silent_samples + BLOCK
                if (
                    self.silent_samples >= 0.7 * RATE
                    or len(self.active) * BLOCK >= 8 * RATE
                ):
                    results.append(self._finish(True))
            self.position += BLOCK
        return results

    def _finish(self, final):
        samples = np.concatenate(self.active)
        result = AudioSegment(
            samples,
            self.origin + self.start / RATE,
            self.origin + (self.start + len(samples)) / RATE,
            final,
        )
        self.active = []
        self.silent_samples = 0
        return result

    def flush(self):
        if not self.active:
            return None
        if len(self.pending):
            self.active.append(self.pending)
            self.pending = np.empty(0, dtype=np.float32)
        return self._finish(False)


class LocalModels:
    """Whisper Base and Kokoro. Each is downloaded, loaded and warmed when something first needs it (#3004)."""

    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()  # two threads that need one engine get one download and one load
        self.whisper = self.kokoro = None
        # Validate the bundled VAD before claiming input readiness.
        StreamingVad()(np.zeros(BLOCK, dtype=np.float32))

    def prepare(self, name, progress=lambda **_: None):
        """Make "whisper-base" or "kokoro" ready to use, silently."""
        with self.lock:
            if (self.whisper if name == "whisper-base" else self.kokoro) is not None:
                return
            from .assets import ensure_models
            from .control import manifest

            folder = ensure_models(self.root, progress, {name: manifest()["bundles"][name]})[name]
            if name == "whisper-base":
                progress(state="warming", detail="Loading Whisper Base")
                self.whisper = self._load_whisper(folder)
            else:
                progress(state="warming", detail="Loading Kokoro")
                self.kokoro = self._load_kokoro(folder)

    @staticmethod
    def _load_whisper(folder):
        from faster_whisper import WhisperModel

        whisper = WhisperModel(str(folder), device="cpu", compute_type="int8", local_files_only=True)
        segments, _ = whisper.transcribe(
            np.zeros(RATE, dtype=np.float32),
            language="en",
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            temperature=0,
        )
        # Decoding is lazy: consuming the generator is part of the warm-up.
        for _ in segments:
            pass
        return whisper

    @staticmethod
    def _load_kokoro(folder):
        from kokoro_onnx import Kokoro

        kokoro = Kokoro(str(folder / "kokoro-v1.0.int8.onnx"), str(folder / "voices-v1.0.bin"))
        kokoro.create("Voice is ready.", voice="af_heart", speed=1.0, lang="en-us")
        return kokoro

    def transcribe(self, audio, names=()):
        if self.whisper is None:
            self.prepare("whisper-base")
        # Whisper spells names it was primed with: "Aquamarine", not "Awkwamari".
        others = [n for n in names if n.lower() != "kollab"]
        segments, info = self.whisper.transcribe(
            audio,
            beam_size=1,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
            initial_prompt=(
                f"The assistant is called {', '.join(others)}, or Kollab."
                if others
                else "Kollab is the assistant's name."
            ),
            temperature=0,
        )
        # Whisper can hallucinate repetitions on a tiny trailing fragment at the
        # hard segment boundary. Keep only acoustically supported decodes, with
        # no temperature fallback that invents text from the residual noise.
        accepted = [
            s.text.strip()
            for s in segments
            if s.avg_logprob >= -1.0
            and s.no_speech_prob < 0.6
            and s.compression_ratio <= 2.4
        ]
        return " ".join(accepted).strip(), info.language

    def synthesize(self, text, voice="af_heart", speed=1.0):
        if self.kokoro is None:
            self.prepare("kokoro")
        return self.kokoro.create(
            text,
            voice=voice,
            speed=speed,
            lang="en-gb" if voice.startswith("b") else "en-us",
        )


class StreamPlayer:
    """Plays chunks back to back on one open output stream.

    Nothing reaches the device until PREBUFFER_S, or the larger lead the
    speech queue sets for a run, is queued, so a synthesizer running near real
    time cannot stutter; finish() plays the rest and releases the device.
    """

    PREBUFFER_S = 0.4

    def __init__(self):
        self.stream = None
        self.rate = None
        self.pending = []
        self.lead = 0.0  # seconds to hold before starting (SpeechQueue, per run)
        self.played = self.underruns = 0  # per open stream, logged on finish
        # echo.PlaybackReference: what plays and when, for echo cancellation.
        self.reference = None
        self.sounds_until = 0.0  # monotonic time the audio handed over ends

    def _send(self, audio):
        """Write to the device, telling the reference when this audio sounds."""
        if self.reference is not None:
            start = max(self.sounds_until, time.monotonic() + self.stream.latency)
            self.sounds_until = self.reference.play(audio, self.rate, start)
        return self.stream.write(audio[:, None])

    def write(self, samples, rate, cancelled: threading.Event) -> bool:
        """Blocking like the device. False (and nothing more plays) once cancelled."""
        import sounddevice as sd

        audio = np.asarray(samples, dtype=np.float32)
        if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
            raise ValueError("Speech engine returned invalid waveform samples")
        if cancelled.is_set():
            self.abort()
            return False
        if self.stream is not None and rate != self.rate:
            self.finish()
        if self.stream is None:
            self.stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
            self.rate = rate
        if not self.stream.active:
            self.pending.append(audio)
            if sum(map(len, self.pending)) < max(self.PREBUFFER_S, self.lead) * rate:
                return True
            audio, self.pending = np.concatenate(self.pending), []
            self.stream.start()
        for offset in range(0, len(audio), 512):
            if cancelled.is_set():
                self.abort()
                return False
            # write() reports an underrun: the device ran dry before this chunk.
            self.underruns += bool(self._send(audio[offset : offset + 512]))
        self.played += len(audio)
        return True

    def finish(self):
        """Play what is still buffered, wait for the device, then release it."""
        if self.stream is None:
            return
        try:
            if self.pending:
                audio, self.pending = np.concatenate(self.pending), []
                self.stream.start()
                self._send(audio)
                self.played += len(audio)
            if self.stream.active:
                self.stream.stop()
            log.info(
                "Speech playback: %.1fs of audio, %d underruns, %.1fs lead",
                self.played / self.rate,
                self.underruns,
                max(self.PREBUFFER_S, self.lead),
            )
        finally:
            self.stream.close()
            self.stream, self.pending = None, []
            self.played = self.underruns = 0
            self.sounds_until = 0.0

    def abort(self):
        """Drop everything buffered and release the device at once."""
        if self.stream is None:
            return
        try:
            if self.stream.active:
                self.stream.abort()
        finally:
            if self.reference is not None:
                self.reference.cut()  # what was still buffered never sounds
            self.stream.close()
            self.stream, self.pending = None, []
            self.played = self.underruns = 0
            self.sounds_until = 0.0
