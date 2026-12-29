"""The VibeVoice worker reads its model and its tokenizer from this computer."""

import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

from kollabor_voice.vibevoice_worker import Engine

CONFIG = {
    "vibevoice_device": "cpu",
    "vibevoice_cfg": 1.5,
    "vibevoice_steps": 5,
    "prompt_path": "/voices/carter.pt",
    "tokenizer_path": "/models/qwen-tokenizer",
    "code_path": "/models/vibevoice-code",
}


def stub_runtime(monkeypatch):
    """torch and vibevoice fakes that record what the model and the processor load."""
    calls = {}
    monkeypatch.setattr(sys, "path", list(sys.path))

    class Loaded:
        def to(self, device):
            return self

        def eval(self):
            pass

        def set_ddpm_inference_steps(self, num_steps):
            pass

    def loader(name):
        def from_pretrained(path, **kwargs):
            calls[name] = (path, kwargs)
            return Loaded()

        return SimpleNamespace(from_pretrained=from_pretrained)

    def read_settings(folder):
        calls["processor"] = json.loads(Path(folder, "preprocessor_config.json").read_text())
        return Loaded()

    torch = ModuleType("torch")
    torch.backends = SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True))
    torch.cuda = SimpleNamespace(is_available=lambda: False)
    torch.float32, torch.bfloat16 = "full", "half"
    torch.load = lambda *args, **kwargs: None
    modeling = ModuleType("vibevoice.modular.modeling_vibevoice_streaming_inference")
    modeling.VibeVoiceStreamingForConditionalGenerationInference = loader("model")
    processing = ModuleType("vibevoice.processor.vibevoice_streaming_processor")
    processing.VibeVoiceStreamingProcessor = SimpleNamespace(from_pretrained=read_settings)
    for name, module in {
        "torch": torch,
        "vibevoice": ModuleType("vibevoice"),
        "vibevoice.modular": ModuleType("vibevoice.modular"),
        "vibevoice.processor": ModuleType("vibevoice.processor"),
        modeling.__name__: modeling,
        processing.__name__: processing,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return calls


def test_every_file_is_read_from_this_computer(monkeypatch, tmp_path):
    calls = stub_runtime(monkeypatch)
    (tmp_path / "preprocessor_config.json").write_text(
        json.dumps({"db_normalize": True, "language_model_pretrained_name": "Qwen/Qwen2.5-0.5B"})
    )

    Engine({**CONFIG, "model_path": str(tmp_path)})

    assert sys.path[0] == "/models/vibevoice-code"
    assert calls["model"][0] == str(tmp_path) and "revision" not in calls["model"][1]
    # The processor would fetch the tokenizer that its settings name.
    assert calls["processor"] == {"db_normalize": True, "language_model_pretrained_name": "/models/qwen-tokenizer"}


def test_a_persons_own_model_may_have_no_processor_settings(monkeypatch, tmp_path):
    calls = stub_runtime(monkeypatch)

    Engine({**CONFIG, "model_path": str(tmp_path)})

    assert calls["processor"] == {"language_model_pretrained_name": "/models/qwen-tokenizer"}


def test_it_takes_half_the_memory_on_a_graphics_chip(monkeypatch, tmp_path):
    calls = stub_runtime(monkeypatch)
    precision = {}
    for device in ("mps", "cpu"):
        Engine({**CONFIG, "model_path": str(tmp_path), "vibevoice_device": device})
        precision[device] = calls["model"][1]["torch_dtype"]
    assert precision == {"mps": "half", "cpu": "full"}
