"""The picture tools wait for a page that loads slowly on a busy computer (#4001)."""

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts/readme_shots/capture.py"
SLOWEST = 34_000  # the red run gave up this many milliseconds after the picture before


@pytest.fixture(scope="module")
def shots():
    sync_api = ModuleType("playwright.sync_api")
    sync_api.Locator = sync_api.Page = object
    sync_api.sync_playwright = lambda: None
    stubs = {"playwright": ModuleType("playwright"), "playwright.sync_api": sync_api}
    spec = importlib.util.spec_from_file_location("readme_shots_capture_4001", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs), patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
        spec.loader.exec_module(module)
    return module


class Item:
    """One element. It is not there until somebody waits for it long enough, and not before what opens it is clicked."""

    def __init__(self, page, name, index=None):
        self.page, self.name, self.index = page, name, index

    @property
    def first(self):
        return self.nth(0)

    @property
    def last(self):
        return self.nth(1 if self.name == r"checkout\.py" else 0)

    def nth(self, index):
        return Item(self.page, self.name, index)

    def get_by_role(self, _role, *, name, exact=False):
        return self.page.item(name)

    def count(self):
        if self.index is None:
            return int(any(name == self.name for name, _index in self.page.there))
        return int((self.name, self.index) in self.page.there)

    is_visible = count

    def get_attribute(self, _name):
        return "false"

    def wait_for(self, *, state, timeout):
        opener = self.page.opened_by.get(self.name)
        if timeout < SLOWEST or (opener and opener not in self.page.clicked):
            raise TimeoutError(self.name)
        self.page.there.add((self.name, 0 if self.index is None else self.index))

    def click(self, *, timeout=30_000):
        index = 0 if self.index is None else self.index
        if (self.name, index) not in self.page.there:
            self.wait_for(state="visible", timeout=timeout)
        self.page.clicked.append(self.name)


class SlowPage:
    def __init__(self, opened_by):
        self.opened_by, self.there, self.clicked = opened_by, set(), []

    def item(self, name):
        return Item(self, name.pattern if isinstance(name, re.Pattern) else name)

    def locator(self, selector):
        return self.item(selector)

    def get_by_role(self, _role, *, name, exact=False):
        return self.item(name)

    def get_by_text(self, text, *, exact=False):
        return self.item(text)

    def wait_for_timeout(self, _milliseconds):
        pass


def test_the_phone_chat_opens_on_a_slow_page(shots):
    page = SlowPage({"Koordinator": "sidebar", "Reviewed the diff:": "Koordinator"})
    review = shots.open_phone_review(page)
    assert page.clicked == ["sidebar", "Koordinator"]
    assert review.name == "Reviewed the diff:" and review.count()


def test_the_file_cards_open_on_a_slow_page(shots):
    group = '[data-slot="tool-group-trigger"]'
    page = SlowPage({r"cart\.py": group, r"checkout\.py": group})
    first, checkout = shots.open_file_cards(page)
    assert page.clicked == [group]
    assert first.count() and checkout.nth(1).count()


def test_a_chat_without_the_review_still_stops_the_run(shots):
    page = SlowPage({"Koordinator": "sidebar", "Reviewed the diff:": "never"})
    with pytest.raises(TimeoutError, match="Reviewed the diff"):
        shots.open_phone_review(page)
