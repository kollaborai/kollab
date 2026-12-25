"""The demo video holds a quiet lead-in and shows the prompt being typed (refs #2490)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_demo_runner_start", ROOT / "scripts/readme_shots/run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakePage:
    def __init__(self, clock, events):
        self.clock, self.events = clock, events

    def add_style_tag(self, content):
        self.events.append(("style", content))

    def wait_for_timeout(self, ms):
        self.events.append(("wait", ms))
        self.clock.now += ms / 1000


class FakeComposer:
    def __init__(self, events):
        self.events = events

    def click(self):
        self.events.append(("click", None))

    def fill(self, text):
        self.events.append(("fill", text))

    def press_sequentially(self, text, delay=0):
        self.events.append(("type", text, delay))

    def press(self, key):
        self.events.append(("press", key))


def test_quiet_lead_in_then_prompt_typed(monkeypatch):
    clock, events = Clock(), []
    monkeypatch.setattr(runner.time, "monotonic", clock)
    started = runner.type_story(FakePage(clock, events), FakeComposer(events), video_started=100.0)

    kinds = [event[0] for event in events]
    # The quiet chat holds for longer than the lead-in the encoder keeps.
    assert kinds[0] == "wait" and events[0][1] / 1000 > runner.LEAD_IN
    assert started >= events[0][1] / 1000
    # The prompt is typed key by key, never pasted, then sent.
    assert "fill" not in kinds
    typed = [event for event in events if event[0] == "type"]
    assert typed and typed[0][1] == runner.STORY and typed[0][2] > 0
    assert events[-1] == ("press", "Enter")


def test_workspace_views_are_warmed_off_camera():
    capture = (ROOT / "scripts/readme_shots/capture.py").read_text(encoding="utf-8")
    story = (ROOT / "scripts/readme_shots/run.py").read_text(encoding="utf-8")
    # The tour waits for checkout.py's code, and the editor's first-load screen happens
    # before the story starts, outside the part of the recording the encoder keeps.
    assert 'open_in_editor(page, "checkout.py", r"COUPONS")' in capture
    assert "def warm_workspace_views" in capture
    assert story.index("warm_workspace_views(page)") < story.index("story_started = type_story(")
