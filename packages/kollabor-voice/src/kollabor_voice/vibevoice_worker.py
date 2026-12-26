"""Isolated VibeVoice inference worker. Streams waveform chunks and never plays audio."""

from __future__ import annotations

import base64
import contextlib
import copy
import json
import sys
import tempfile
import threading
from pathlib import Path

try:
    from . import voice_file
except ImportError:  # its own runtime runs this file as a script
    import voice_file


class Engine:
    def __init__(self, config):
        sys.path.insert(0, config["code_path"])
        import torch
        from vibevoice.modular.modeling_vibevoice_streaming_inference import (
            VibeVoiceStreamingForConditionalGenerationInference,
        )
        from vibevoice.processor.vibevoice_streaming_processor import (
            VibeVoiceStreamingProcessor,
        )

        self.torch = torch
        device = config["vibevoice_device"]
        if device == "auto":
            device = (
                "mps"
                if torch.backends.mps.is_available()
                else "cuda" if torch.cuda.is_available() else "cpu"
            )
        if device == "mps" and not torch.backends.mps.is_available():
            raise ValueError("MPS is unavailable; choose auto or cpu in /voice config")
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA is unavailable; choose auto or cpu in /voice config")
        self.device = device
        model = config["model_path"]
        # The processor loads the tokenizer that its settings name, from the internet. Name the copy that is here.
        settings = Path(model) / "preprocessor_config.json"
        settings = json.loads(settings.read_text()) if settings.is_file() else {}
        settings["language_model_pretrained_name"] = config["tokenizer_path"]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "preprocessor_config.json").write_text(json.dumps(settings))
            self.processor = VibeVoiceStreamingProcessor.from_pretrained(folder)
        self.model = VibeVoiceStreamingForConditionalGenerationInference.from_pretrained(
            model,
            # As the file has it. In full precision it takes 6.6 GB instead of 3.1 GB, and speaks no better or faster.
            torch_dtype=torch.float32 if device == "cpu" else torch.bfloat16,
            attn_implementation="sdpa",
            device_map=None,
        ).to(
            device
        )
        self.model.eval()
        self.tune(config)
        self.rate = int(
            getattr(
                getattr(self.processor, "audio_processor", None), "sampling_rate", 24000
            )
        )

    def tune(self, config):
        """The voice and the way it speaks. The model stays as it is."""
        self.prompt = self.torch.load(
            config["prompt_path"], map_location=self.device, weights_only=False, pickle_module=voice_file
        )
        self.cfg = config["vibevoice_cfg"]
        self.model.set_ddpm_inference_steps(num_steps=config["vibevoice_steps"])

    def stream(self, text, emit):
        """Pass each audio chunk to emit while the rest is still generating."""
        import numpy as np
        from vibevoice.modular.streamer import AudioStreamer

        inputs = self.processor.process_input_with_cached_prompt(
            text=text,
            cached_prompt=self.prompt,
            padding=True,
            return_tensors="pt",
            return_attention_mask=True,
        )
        inputs = {
            key: value.to(self.device) if self.torch.is_tensor(value) else value
            for key, value in inputs.items()
        }
        streamer, stop, failed = AudioStreamer(batch_size=1), threading.Event(), []

        def generate():
            try:
                with self.torch.inference_mode():
                    self.model.generate(
                        **inputs,
                        cfg_scale=self.cfg,
                        tokenizer=self.processor.tokenizer,
                        generation_config={"do_sample": False},
                        verbose=False,
                        all_prefilled_outputs=copy.deepcopy(self.prompt),
                        audio_streamer=streamer,
                        return_speech=False,
                        stop_check_fn=stop.is_set,
                    )
            except BaseException as exc:  # noqa: BLE001 - reported to the service
                failed.append(exc)
            finally:
                streamer.end()

        thread = threading.Thread(target=generate, name="vibevoice", daemon=True)
        thread.start()
        total = 0
        try:
            for chunk in streamer.get_stream(0):
                audio = chunk.float().numpy().reshape(-1)
                total += audio.size
                if total > self.rate * 120 or not np.isfinite(audio).all():
                    raise RuntimeError("VibeVoice returned an invalid waveform")
                if audio.size:
                    emit(audio.astype("<f4"))
        finally:
            stop.set()  # a no-op once generation ended; halts it after an error
            thread.join()
        if failed:
            raise failed[0]
        if not total:
            raise RuntimeError("VibeVoice returned no waveform")


def main():
    output = sys.stdout
    engine = None
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            with contextlib.redirect_stdout(sys.stderr):
                if request["op"] == "prepare":
                    engine = Engine(request["config"])
                    engine.stream("Voice is ready to respond.", lambda _: None)
                    response = {
                        "ok": True,
                        "device": engine.device,
                        "rate": engine.rate,
                    }
                elif request["op"] == "tune" and engine is not None:
                    engine.tune(request["config"])
                    response = {"ok": True}
                elif request["op"] == "stream" and engine is not None:
                    identity = request.get("id")

                    def emit(samples):
                        chunk = base64.b64encode(samples.tobytes()).decode()
                        output.write(
                            json.dumps({"id": identity, "chunk": chunk}) + "\n"
                        )
                        output.flush()

                    engine.stream(request["text"], emit)
                    response = {"ok": True, "done": True, "rate": engine.rate}
                else:
                    raise ValueError("Unknown speech request")
        except Exception as exc:
            response = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        response["id"] = request.get("id")
        output.write(json.dumps(response) + "\n")
        output.flush()


if __name__ == "__main__":
    main()
