"""Regression coverage for notice dismissal in the README shot harness."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "readme_shots"


def _load_module(name: str, path: Path, modules: dict[str, ModuleType] | None = None) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    with patch.dict(sys.modules, modules or {}):
        spec.loader.exec_module(module)
    return module


class _DismissButton:
    def __init__(self, actionable_after_ms: int = 4_000) -> None:
        self.actionable_after_ms = actionable_after_ms
        self.dismissed = False
        self.timeouts: list[int] = []

    def count(self) -> int:
        return 0 if self.dismissed else 1

    def nth(self, index: int) -> _DismissButton:
        assert index == 0
        return self

    def is_visible(self) -> bool:
        return not self.dismissed

    def click(self, *, timeout: int) -> None:
        self.timeouts.append(timeout)
        if timeout < self.actionable_after_ms:
            raise TimeoutError(f"Locator.click: Timeout {timeout}ms exceeded.")
        self.dismissed = True


class _Page:
    def __init__(self) -> None:
        self.dismiss_button = _DismissButton()

    def get_by_role(self, role: str, *, name: str, exact: bool) -> _DismissButton:
        assert role == "button"
        assert name == "Dismiss"
        assert exact
        return self.dismiss_button


def _capture_module() -> ModuleType:
    playwright = ModuleType("playwright")
    playwright.__path__ = []  # type: ignore[attr-defined]
    sync_api = ModuleType("playwright.sync_api")
    sync_api.Locator = object  # type: ignore[attr-defined]
    sync_api.Page = object  # type: ignore[attr-defined]
    sync_api.sync_playwright = lambda: None  # type: ignore[attr-defined]
    playwright.sync_api = sync_api  # type: ignore[attr-defined]
    return _load_module(
        "issue_2279_readme_shots_capture",
        SCRIPTS / "capture.py",
        {"playwright": playwright, "playwright.sync_api": sync_api},
    )


class ReadmeShotsNoticeDismissalTests(unittest.TestCase):
    def test_both_capture_paths_wait_for_a_temporarily_blocked_dismiss_button(self) -> None:
        capture = _capture_module()
        run = _load_module("issue_2279_readme_shots_run", SCRIPTS / "run.py")

        for dismiss_notices in (capture.dismiss_notices, run.dismiss_notices):
            with self.subTest(helper=dismiss_notices.__module__):
                page = _Page()
                dismiss_notices(page)
                self.assertGreaterEqual(page.dismiss_button.timeouts[0], 4_000)
                self.assertTrue(page.dismiss_button.dismissed)


if __name__ == "__main__":
    unittest.main()
