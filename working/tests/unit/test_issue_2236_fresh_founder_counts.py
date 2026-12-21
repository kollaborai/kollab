"""A new network counts its founder before any join code (#2236).

The engine offers Use This Computer's Network only through a folder whose
halt snapshot counts it (#2135). A founder that has not made a join code yet
must already count there, the same view admission uses.
"""

from __future__ import annotations

from .test_network_control import machine


def test_a_new_network_counts_its_founder_in_the_first_snapshot(tmp_path):
    f = machine(tmp_path, "f")

    snapshot = f.halt_snapshot()

    assert snapshot["counts"] is True
    assert snapshot["network"] == f.network_id()
    assert f.admit_refusal() == ""  # the same answer admission gives


def test_a_device_that_joined_still_never_founds(tmp_path):
    m = machine(tmp_path, "m", inviter="ee" * 32)

    snapshot = m.halt_snapshot()

    assert "founder" not in m.data
    assert snapshot["counts"] is False
