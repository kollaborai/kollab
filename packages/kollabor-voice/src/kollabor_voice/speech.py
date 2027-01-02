"""The device service's selectable synthesis backend; playback stays in SpeechQueue."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import select
import subprocess
import threading
import uuid
from pathlib import Path

from .control import manifest
from .speech_settings import speech_errors, speech_key
from .spoken_form import spoken_form


class VibeVoiceWorker:
    unread = b""  # what came after the line that was read last

    def __init__(self, root, preferences, progress):
        from .bootstrap import start_with

        self.root = root
        config = self._config(preferences, progress)

        def start(python):
            progress(state="warming", detail="Warming VibeVoice Realtime 0.5B")
            self._start(root, python, config)

        spec = manifest()["tts"]["vibevoice"]
        start_with(root, spec, start, progress, "Installing isolated VibeVoice support")

    def tune(self, preferences, progress):
        """Another voice, or another way to speak, with the model that is loaded."""
        self.exchange({"op": "tune", "config": self._config(preferences, progress)})

    def _config(self, preferences, progress):
        from .assets import ensure_models
        from .parts import vibevoice_files

        spec = manifest()["tts"]["vibevoice"]
        paths = ensure_models(self.root, progress, vibevoice_files(preferences))
        model = paths.get("vibevoice") or Path(preferences["vibevoice_model"]).expanduser()
        prompt = preferences["vibevoice_prompt"]
        if not prompt:
            prompt = paths["vibevoice-prompts"] / spec["voices"][preferences["vibevoice_voice"]]["name"]
        return {
            **preferences,
            "prompt_path": str(Path(prompt).expanduser()),
            "model_path": str(model),
            "tokenizer_path": str(paths["qwen2.5-tokenizer"]),
            "code_path": str(paths["vibevoice-code"]),
        }

    def _start(self, root, python, config):
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            in {
                "HOME",
                "PATH",
                "TMPDIR",
                "LANG",
                "USER",
                "LOGNAME",
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "NO_PROXY",
                "SSL_CERT_FILE",
                "SSL_CERT_DIR",
            }
        }
        env["HF_HUB_OFFLINE"] = "1"  # every file was verified above; a start needs no network
        env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
        logs = root / "logs"
        logs.mkdir(exist_ok=True)
        with (logs / "vibevoice.log").open("ab") as log:
            self.process = subprocess.Popen(
                [str(python), str(Path(__file__).with_name("vibevoice_worker.py"))],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                env=env,
            )
        try:
            self.ready = self.exchange({"op": "prepare", "config": config}, timeout=300)
        except BaseException:
            self.close()
            raise

    def exchange(self, request, timeout=120):
        response = self._receive(self._send(request), timeout)
        if not response.get("ok"):
            raise RuntimeError(response.get("error", "VibeVoice inference failed"))
        return response

    def stream(self, text, timeout=120):
        """Yield float32 chunks while VibeVoice is still generating the rest."""
        import numpy as np

        identity = self._send({"op": "stream", "text": text})
        finished = False
        try:
            while True:
                response = self._receive(identity, timeout)
                if "chunk" not in response:
                    finished = True
                    if not response.get("ok"):
                        raise RuntimeError(
                            response.get("error", "VibeVoice inference failed")
                        )
                    return
                audio = np.frombuffer(
                    base64.b64decode(response["chunk"], validate=True), dtype="<f4"
                ).copy()
                if not len(audio) or not np.isfinite(audio).all():
                    raise RuntimeError("VibeVoice returned invalid waveform samples")
                yield audio
        finally:
            # Stopped early (a cancelled sentence): read the rest of this answer
            # so the next request never receives its chunks.
            while not finished:
                finished = "chunk" not in self._receive(identity, timeout)

    def _send(self, request):
        identity = uuid.uuid4().hex
        request = {**request, "id": identity}
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        self.process.stdin.flush()
        return identity

    def _receive(self, identity, timeout):
        # Several lines can come at once. readline() would take them all and give one, and select would then wait for
        # the others although they are here.
        while b"\n" not in self.unread:
            if not select.select([self.process.stdout], [], [], timeout)[0]:
                self.close()
                raise TimeoutError("VibeVoice inference timed out")
            more = os.read(self.process.stdout.fileno(), 1 << 16)
            if not more or len(self.unread) > 16 * 1024 * 1024:
                raise RuntimeError("VibeVoice worker stopped or returned excessive audio")
            self.unread += more
        line, _, self.unread = self.unread.partition(b"\n")
        response = json.loads(line)
        if response.get("id") != identity:
            self.close()
            raise RuntimeError("VibeVoice response identity differs")
        return response

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.process.stdin.close()
        self.process.stdout.close()


class SpeechEngine:
    def __init__(self, root, kokoro, prepare=None):
        self.root, self.kokoro = root, kokoro
        self.prepare = prepare  # downloads and loads Kokoro, once somebody picks it
        self.lock = threading.RLock()
        self.worker = None
        self.key = None
        self.preferences = None
        self.state = {"state": "off", "engine": None}

    def status(self):
        state = dict(self.state)
        if self.worker and self.worker.process.poll() is not None:
            state.update(
                state="error", detail="VibeVoice worker stopped"
            )
        return state

    def configure(self, force=False):
        from .speech_settings import load_speech_preferences

        with self.lock:
            preferences = load_speech_preferences(self.root)
            key = speech_key(preferences)
            if not force and key == self.key:
                return
            self.key = key
            engine = preferences["tts_engine"]
            tune = not force and self._same_model(preferences)

            def progress(**state):
                self.state = {"engine": engine, **state}

            if not tune:
                progress(state="loading", detail="Preparing speech engine")
            try:
                errors = speech_errors(preferences, check_files=True)
                if errors:
                    raise ValueError("; ".join(errors.values()))
                if tune:  # takes a moment, and a talk goes on meanwhile
                    self.worker.tune(preferences, lambda **_: None)
                else:
                    if self.worker:
                        self.worker.close()
                        self.worker = None
                    if engine == "vibevoice":
                        self.worker = VibeVoiceWorker(self.root, preferences, progress)
                    elif self.prepare:
                        self.prepare(progress)
                self.state = {
                    "state": "ready",
                    "engine": engine,
                    "voice": (
                        preferences["vibevoice_prompt"]
                        or preferences["vibevoice_voice"]
                        if engine == "vibevoice"
                        else preferences["kokoro_voice"]
                    ),
                    "pid": self.worker.process.pid if self.worker else None,
                    "device": self.worker.ready["device"] if self.worker else "cpu",
                    "detail": "Speech engine ready",
                }
                self.preferences = preferences
            except Exception as exc:
                progress(state="error", detail=str(exc))
                raise

    def _same_model(self, preferences) -> bool:
        """The model that these settings need is loaded and answers."""
        keys = ("tts_engine", "vibevoice_model", "vibevoice_device")
        same = self.preferences and all(self.preferences[key] == preferences[key] for key in keys)
        return bool(self.worker and same and self.status()["state"] == "ready")

    def stream(self, text):
        """Yield (samples, rate) chunks; VibeVoice yields while it generates.

        Every TTS path (the web UI room, /voice) ends here, so this is where a
        reply becomes speakable: nothing else reaches an engine.
        """
        text = spoken_form(text)
        if not text:
            return
        with self.lock:
            # A failed engine (timed out, worker died) starts again here, on the
            # next sentence, instead of failing every sentence after it.
            # ponytail: a crash-looping engine pays its load per sentence; add a
            # backoff if that shows up.
            self.configure(force=self.status()["state"] == "error")
            if self.status()["state"] != "ready":
                raise RuntimeError(self.status()["detail"])
            preferences = self.preferences
            if preferences["tts_engine"] == "vibevoice":
                rate = self.worker.ready["rate"]
                try:
                    with contextlib.closing(self.worker.stream(text)) as chunks:
                        for samples in chunks:
                            yield samples, rate
                except Exception as exc:
                    self.state.update(state="error", detail=str(exc))
                    raise
                return
            if (
                preferences["kokoro_voice"] == "af_heart"
                and preferences["kokoro_speed"] == 1
            ):
                yield self.kokoro(text)
            else:
                yield self.kokoro(
                    text,
                    voice=preferences["kokoro_voice"],
                    speed=preferences["kokoro_speed"],
                )

    def close(self):
        with self.lock:
            if self.worker:
                self.worker.close()
                self.worker = None
