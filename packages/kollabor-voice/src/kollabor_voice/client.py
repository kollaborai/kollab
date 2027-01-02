"""Small async client. Agent processes never import models or audio libraries."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .control import (
    MAX_REQUEST,
    PROTOCOL,
    VoiceError,
    prepare_root,
    service_root,
    socket_path,
    want_setup,
)
from .module_runtime import isolated_env, module_command

# A setup nobody waits for ends after this long. A busy computer may delay the sign of a waiting chat by seconds.
SETUP_WANTED_SECONDS = 10.0
# A setup that shows no new step for this long is over. One that moves may take hours: the connection decides.
SETUP_STILL_SECONDS = 1000.0


@contextlib.asynccontextmanager
async def waiting_for_setup(root: Path | None = None):
    """Keep the shared voice setup running for as long as this block runs."""
    root = root or service_root()

    async def beat():
        while True:
            want_setup(root)
            await asyncio.sleep(1)

    task = asyncio.create_task(beat(), name="voice-setup-wanted")
    try:
        yield
    finally:
        task.cancel()


class VoiceClient:
    def __init__(self, root: Path | None = None):
        self.root = root or service_root()

    async def call(self, op: str, **params) -> dict:
        async def exchange():
            reader, writer = await asyncio.open_unix_connection(
                str(socket_path(self.root)), limit=MAX_REQUEST
            )
            try:
                payload = (
                    json.dumps({"protocol": PROTOCOL, "op": op, **params}).encode()
                    + b"\n"
                )
                if len(payload) > MAX_REQUEST:
                    raise VoiceError(
                        "too_large", "Voice request exceeds the size limit"
                    )
                writer.write(payload)
                await writer.drain()
                response = json.loads(await reader.readline())
                if response.get("protocol") != PROTOCOL:
                    raise VoiceError(
                        "incompatible",
                        "Voice service version differs; restart the voice service after updating Kollab",
                    )
                if not response.get("ok"):
                    raise VoiceError(
                        response.get("code", "service_error"),
                        response.get("error", "Voice service failed"),
                    )
                return response["result"]
            finally:
                writer.close()
                await writer.wait_closed()

        # claim rides the lifecycle lock; a slow capture teardown (CoreAudio
        # stop, VAD model load) can legitimately exceed a 2s budget while the
        # server still completes the claim. Callers retry on TimeoutError.
        # The start of a reading ends a talk and loads the same model.
        budget = {"claim": 8.0, "speaker_read": 8.0, "dictate": 60.0}.get(op, 2.0)
        try:
            return await asyncio.wait_for(exchange(), budget)
        except TimeoutError:
            # str(asyncio.TimeoutError()) is empty; give the stop log and the
            # status line a real reason.
            raise TimeoutError(
                f"voice service did not answer '{op}' within {budget:g}s"
            ) from None

    def launch(self) -> None:
        """Start the shared service. Its setup ends once nobody waits for it."""
        self._start("--while-wanted", SETUP_WANTED_SECONDS)

    def bring(self, model: str) -> subprocess.Popen:
        """Bring one model in a process of its own group (bootstrap.bring), which says on its last line what failed."""
        return self._start("--bring", model, stdout=subprocess.PIPE)

    def _start(self, *args, stdout=None) -> subprocess.Popen:
        if os.name != "posix":
            raise VoiceError(
                "unsupported",
                "The local voice service currently requires macOS or Linux",
            )
        prepare_root(self.root)
        logs = self.root / "logs"
        logs.mkdir(exist_ok=True)
        # Pass the installed package directory, not a repository-relative path.
        # This works for wheels and editable installs without installing Kollab
        # or its AI credentials into the isolated audio environment.
        # The audio service needs OS/runtime settings, never provider credentials.
        allowed = {
            "HOME",
            "PATH",
            "TMPDIR",
            "LANG",
            "LC_ALL",
            "USER",
            "LOGNAME",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "NO_PROXY",
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
            "UV_CACHE_DIR",
            "HF_HOME",  # model files that Hugging Face tools downloaded are used again
            "HF_HUB_CACHE",
        }
        env = isolated_env(
            {key: value for key, value in os.environ.items() if key in allowed}
        )
        with (logs / "service.log").open("ab") as log:
            return subprocess.Popen(
                module_command(sys.executable, "kollabor_voice.bootstrap", "--root", self.root, *args),
                stdin=subprocess.DEVNULL,
                stdout=stdout or log,
                stderr=log,
                start_new_session=True,
                env=env,
                close_fds=True,
            )

    def setup_status(self) -> dict:
        try:
            data = json.loads((self.root / "setup.json").read_text())
            if os.name == "nt":
                # os.kill(pid, 0) signals the process on Windows (#460)
                from kollabor_config.proc_ctl import pid_alive

                running = pid_alive(int(data["pid"]))
            else:
                running = True
                try:
                    os.kill(int(data["pid"]), 0)
                except ProcessLookupError:
                    running = False
            if not running:
                if data.get("state") == "error":
                    return data  # it exited after writing why
                return {
                    **data,
                    "state": "error",
                    "detail": "Voice setup stopped",
                }
            if time.time() - data["updated_at"] > 960:
                return {
                    "state": "error",
                    "detail": "Voice setup stopped",
                }
            return data
        except (OSError, ValueError, KeyError):
            return {"state": "starting", "detail": "Checking local voice service"}

    async def ensure(self, progress) -> dict:
        """The running service's status. Until its models are ready, the caller goes on with waiting_for_setup."""
        want_setup(self.root)
        try:
            return await self.call("status")
        except (OSError, asyncio.TimeoutError, ValueError):
            pass
        self.launch()
        # Cancelling this wait ends the setup, unless another chat waits too.
        # Only an explicit claim can open the mic.
        launched = started = moved = time.time()
        last = None
        while time.time() - moved < SETUP_STILL_SECONDS:
            want_setup(self.root)
            if time.time() - started > SETUP_WANTED_SECONDS and not (self.root / "setup.json").exists():
                # The setup another chat had cancelled ended just as this one began. The lock keeps a second one out.
                self.launch()
                started = time.time()
            try:
                return await self.call("status")
            except (OSError, asyncio.TimeoutError, ValueError):
                state = self.setup_status()
                if state.get("state") == "error":
                    if state.get("updated_at", 0) >= launched:
                        raise VoiceError(
                            "setup_failed", state.get("detail", "Voice setup failed")
                        )
                    # An earlier run's failure: this one has not written yet.
                    state = {"state": "starting", "detail": "Starting the voice service"}
                progress_state = {key: value for key, value in state.items() if key != "updated_at"}
                if progress_state != last:
                    last, moved = progress_state, time.time()
                progress(state)
                await asyncio.sleep(0.3)
        raise VoiceError("setup_timeout", "Voice setup timed out")

    async def forget_voiceprint(self) -> bool:
        """Delete the voiceprint, with or without the voice service running. False: there was none."""
        try:
            return (await self.call("speaker_forget"))["forgotten"]
        except (OSError, RuntimeError, ValueError):  # not running, or a service from before the speaker gate
            path = self.root / "voiceprint.json"
            forgotten = path.exists()
            path.unlink(missing_ok=True)
            return forgotten

    async def voice_out(
        self,
        text: str,
        reply_id: str,
        owner_epoch: str,
        producer_id: str,
        token: str,
    ):
        """Agent adapter. Use an explicitly delegated capability; never claim capture.

        Only the spoken-format rules gate the text: no classifier reviews it.
        """
        from .speech_review import format_decision

        decision = format_decision(text)
        if decision:
            return {
                "status": decision.decision,
                "review": decision.to_wire(),
                "ids": [],
            }
        return await self.call(
            "voice_out",
            text=text,
            reply_id=reply_id,
            epoch=owner_epoch,
            producer_id=producer_id,
            token=token,
        )

    async def review_speech(self, text, epoch, token):
        """The on-demand spoken-style classifier op; voice itself never calls it."""
        from .speech_review import SpeechDecision, format_decision

        fixed = format_decision(text)
        if fixed:
            return fixed
        ticket = await self.call(
            "speech_review_submit", text=text, epoch=epoch, token=token
        )
        async with asyncio.timeout(10):
            while True:
                result = await self.call(
                    "speech_review_result",
                    job_id=ticket["job_id"],
                    epoch=epoch,
                    token=token,
                )
                if result["done"]:
                    return SpeechDecision.from_wire(result["result"])
                await asyncio.sleep(0.05)
