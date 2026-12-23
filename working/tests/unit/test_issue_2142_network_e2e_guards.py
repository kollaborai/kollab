"""tests/docker/network_e2e/run.sh proves a message by finding a random file name
in the reply. An empty name would match any reply, so each name must be checked
for its exact shape before the first check that uses it (#2142)."""

import re
from pathlib import Path

RUN = Path(__file__).resolve().parents[2] / "tests" / "docker" / "network_e2e" / "run.sh"


def _guarded_before_use(var: str) -> bool:
    text = RUN.read_text()
    guard = re.search(r'\[\[ "\$' + var + r'" =~ \^entry-\[0-9a-f\]\{8\}\$ \]\]', text)
    use = text.find(f'grep -q "${var}"')
    return guard is not None and use != -1 and guard.start() < use


def test_m1_file_name_is_checked_before_any_reply_check():
    assert _guarded_before_use("NONCE_M1")


def test_m2_file_name_is_checked_before_any_reply_check():
    assert _guarded_before_use("NONCE_M2")
