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


class Astray(Exception):
    """The voice says something else than its sentence."""


class Finger:
    """The voice speaks like a recording, and it gets the words of that too, right before the sentence. A sentence that
    begins like one of them can pull it over: then it reads out the recording, for up to 17 seconds (#3702).

    One head of the model points at the word that is said, like a finger on the text. It stays on the sentence and
    moves on to its end. When the voice goes astray, it points at the recording, or at nothing.

    Where it points is worked out here, from what the head asks at a step and the keys of all places before it. The
    model could tell (`output_attentions`), but then speech takes an eighth longer."""

    def __init__(self, model, size, tokens, watch):
        import numpy as np

        # The text comes after the recording: five tokens, six steps of sound, the next five.
        self.words = [size + i + i // 5 * 6 for i in range(tokens)]
        self.word, self.looks, self.hooks = 0, [], []
        self.fresh, self.passes, self.count, self.keys = [], [], 0, np.zeros((0, 64), "f4")
        speaks = model.model.tts_language_model
        if watch and len(speaks.layers) == 20:  # in another model it is another head
            self.turns = speaks.rotary_emb.inv_freq.float().cpu().numpy()
            layer = speaks.layers[11].self_attn
            self.hooks += [layer.q_proj.register_forward_hook(self._ask)]
            self.hooks += [layer.register_forward_hook(self._keep, with_kwargs=True)]

    def _ask(self, _module, _given, made):
        self.question = made[0, -1, :64]

    def _keep(self, _module, _given, named, _made):
        keys = named["past_key_value"].key_cache[11][0, 0]
        if len(keys) > self.count:  # the pass that has no text has keys of its own, and fewer
            self.fresh += [keys[self.count :].flatten(), self.question]
            self.count = len(keys)
            self.passes.append(self.count)

    def read(self, numbers):
        """Notes where it pointed since the last time. `numbers` are the `fresh` ones, brought to the processor."""
        import numpy as np

        for count in self.passes:
            new = 64 * (count - len(self.keys))
            self.keys = np.concatenate([self.keys, numbers[:new].reshape(-1, 64)])
            question, numbers = numbers[new : new + 64], numbers[new + 64 :]
            if count - 1 in self.words:
                continue  # here the text itself went in
            # The keys are turned to their places already, as the model does it (RoPE). The question is not.
            turn, a, b = (count - 1) * self.turns, question[:32], question[32:]
            question = np.concatenate([a * np.cos(turn) - b * np.sin(turn), b * np.cos(turn) + a * np.sin(turn)])
            look = self.keys @ question / 8
            look = np.exp(look - look.max())
            look = (look / look.sum())[[word for word in self.words if word < count]]
            if look.max() > 0.3:
                self.word = max(self.word, int(look.argmax()))
            self.looks.append((look.sum(), self.word))  # how much of the look is on the sentence, of 1
            # In none of 664 right sentences did it look away for that long. After the last word it may rest.
            steps = 6 if self.word < len(self.words) - 1 else 10
            if len(self.looks) >= steps and sum(on for on, _ in self.looks[-steps:]) < steps * 0.3:
                raise Astray
        self.fresh, self.passes = [], []

    def off(self, step):
        """Whether it had left the sentence when it made this step of the sound. At the last words it may."""
        if not 0 < step <= len(self.looks):
            return False
        on, word = self.looks[step - 1]
        return on < 0.5 and word < len(self.words) - 3

    def lost(self):
        """Whether it never came to the end of the sentence."""
        return bool(self.hooks) and self.word < len(self.words) - 1

    def lift(self):
        for hook in self.hooks:
            hook.remove()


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
        # With a word in front it no longer begins like the recording, which breaks the pull: of 80 tries with the
        # worst sentences 14 went astray without it, and 1 with it.
        for start, last_try in (("", False), ("Sorry, ", False), ("Sorry, ", True)):
            if self._speak(start + text, emit, last_try):
                return
            print("VibeVoice left its sentence, and starts it again", file=sys.stderr, flush=True)

    def _speak(self, text, emit, last_try):
        """Whether it said the sentence. The last try is heard whatever it says, but no longer than a sentence takes."""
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
        tokens = inputs["tts_text_ids"].shape[1]
        size, put = self.prompt["tts_lm"]["last_hidden_state"].shape[1], streamer.put
        finger = Finger(self.model, size, tokens, watch=not last_try)

        def watched(sound, which):
            # One trip from the graphics chip for both: each one makes it wait.
            both = self.torch.cat([sound.flatten(), *finger.fresh]).float().cpu()
            finger.read(both[sound.numel() :].numpy())
            put(both[: sound.numel()][None], which)

        if finger.hooks:
            streamer.put = watched

        def generate():
            try:
                with self.torch.inference_mode():
                    self.model.generate(
                        **inputs,
                        cfg_scale=self.cfg,
                        tokenizer=self.processor.tokenizer,
                        generation_config={"do_sample": False},
                        verbose=False,
                        show_progress_bar=False,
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
        total, held = 0, []
        try:
            for step, chunk in enumerate(streamer.get_stream(0)):
                audio = chunk.float().numpy().reshape(-1)
                total += audio.size
                if total > self.rate * 120 or not np.isfinite(audio).all():
                    raise RuntimeError("VibeVoice returned an invalid waveform")
                if last_try and total > self.rate * (2.5 + 0.6 * tokens):
                    break  # astray again: of 600 sentences the slowest took three quarters of this
                if audio.size:
                    held.append(audio.astype("<f4"))
                if finger.off(step):
                    continue  # it comes back, or nobody should hear this
                while held:
                    emit(held.pop(0))
        finally:
            stop.set()  # a no-op once generation ended; halts it after an error
            thread.join()
            finger.lift()
        if failed and not isinstance(failed[0], Astray):
            raise failed[0]
        if failed or finger.lost():
            emit(np.zeros(self.rate // 3, "<f4"))
            return False
        if not total:
            raise RuntimeError("VibeVoice returned no waveform")
        return True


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
