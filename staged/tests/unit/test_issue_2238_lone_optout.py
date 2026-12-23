"""The only counting machine cannot opt out and lock its network (#2238).

With no counting machine, no machine may add a device. An opt-out that would
leave none is ignored by the count, the way one that takes two counting
machines to one already is (F6), so Do Not Count Here refuses it (F7).
"""

from __future__ import annotations

import pytest

from plugins.hub import network_halt as nh
from plugins.hub.network_control import NO_COUNT_REFUSAL

from .test_network_control import machine


def test_the_only_counting_machine_cannot_stop_counting(tmp_path):
    f = machine(tmp_path, "f")
    f.found()

    with pytest.raises(nh.HaltError, match=NO_COUNT_REFUSAL):
        f.halt_act("no_count", {})

    assert f.view().counts(f.machine_hex)
    assert f.halt_snapshot()["opted_out"] is False


def test_a_network_locked_by_an_earlier_lone_opt_out_admits_again(tmp_path):
    f = machine(tmp_path, "f")
    f.found()
    f._sign_opt_out(opted_out=True)  # a record an older kollab accepted
    f.save()

    assert f.view().counts(f.machine_hex)
    assert f.admit_refusal() == ""
