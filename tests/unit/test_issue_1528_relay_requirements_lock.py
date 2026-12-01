from pathlib import Path


def test_relay_lock_pins_python_312_conditional_dependencies():
    requirements = Path(__file__).parents[2] / "scripts/relay/requirements.txt"
    lines = requirements.read_text(encoding="utf-8").splitlines()
    matches = [index for index, line in enumerate(lines) if line.startswith("typing-extensions==")]

    assert len(matches) == 1
    index = matches[0]
    assert "; python_full_version < '3.13'" in lines[index]
    assert lines[index + 1].startswith("    --hash=sha256:")
    assert lines[index + 2].startswith("    --hash=sha256:")
