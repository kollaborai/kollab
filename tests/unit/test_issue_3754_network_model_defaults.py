"""The manual network check and its documentation share one model default."""

import re
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_network_check_model_defaults_agree():
    workflow_path = ".github/workflows/network-e2e.yml"
    script_path = "tests/docker/network_e2e/run.sh"
    readme_path = "tests/docker/network_e2e/README.md"
    workflow = yaml.load((ROOT / workflow_path).read_text(), Loader=yaml.BaseLoader)
    workflow_model = workflow["on"]["workflow_dispatch"]["inputs"]["model"]["default"]
    script = (ROOT / script_path).read_text()
    readme = (ROOT / readme_path).read_text()
    script_match = re.search(r'OPENROUTER_MODEL="\$\{OPENROUTER_MODEL:-([^}]+)\}"', script)
    readme_match = re.search(r'`OPENROUTER_MODEL` \(default `([^`]+)`\)', readme)
    assert script_match, f"Default missing from {script_path}"
    assert readme_match, f"Default missing from {readme_path}"
    models = {
        workflow_path: workflow_model,
        script_path: script_match.group(1),
        readme_path: readme_match.group(1),
    }
    assert all(models.values()), f"Empty network model default: {models}"
    common = Counter(models.values()).most_common(1)[0][0]
    mismatches = {path: model for path, model in models.items() if model != common}
    assert not mismatches, f"Network model defaults differ: {models}; mismatched: {mismatches}"
