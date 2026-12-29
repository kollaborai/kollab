"""The PR template states the body sections that PR review requires (#3146)."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = ("## Fix brief", "Root cause:", "Regression test:", "## How to see it")


def _gate():
    spec = importlib.util.spec_from_file_location("dod_3146", ROOT / "scripts/pr_gates_dod.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_template_states_the_required_sections():
    text = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
    assert [s for s in REQUIRED if s not in text] == []


def test_unfilled_template_does_not_pass_the_gate_and_a_filled_one_does():
    gate = _gate()
    text = (ROOT / ".github/pull_request_template.md").read_text(encoding="utf-8")
    assert not gate._has_fix_brief(text)
    assert not gate.LINKED_ISSUE_RE.search(text)
    filled = text.replace("## Fix brief\n", "## Fix brief\nRoot cause: a\nRegression test: b\n")
    assert gate._has_fix_brief(filled)
