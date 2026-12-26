import re
from pathlib import Path


def test_aiohttp_pin_is_updated_in_both_script_dependency_sets():
    root = Path(__file__).parents[2]
    discovery = (root / "scripts/discovery/requirements.txt").read_text(
        encoding="utf-8"
    )
    relay_input = (root / "scripts/relay/requirements.in").read_text(encoding="utf-8")
    relay_lock = (root / "scripts/relay/requirements.txt").read_text(encoding="utf-8")

    assert "aiohttp==3.14.5" in discovery
    assert "aiohttp>=3.14.5,<4" in relay_input
    assert "aiohttp==3.14.5" in relay_lock


def test_relay_lock_pins_python_312_conditional_dependencies():
    requirements = Path(__file__).parents[2] / "scripts/relay/requirements.txt"
    lines = requirements.read_text(encoding="utf-8").splitlines()
    matches = [index for index, line in enumerate(lines) if line.startswith("typing-extensions==")]

    assert len(matches) == 1
    index = matches[0]
    # The bound moves with the packages that need it. Python 3.12, which the relay runs on, has to stay below it.
    bound = re.search(r"; python_full_version < '3\.(\d+)'", lines[index])
    assert bound and int(bound[1]) > 12
    assert lines[index + 1].startswith("    --hash=sha256:")
    assert lines[index + 2].startswith("    --hash=sha256:")
