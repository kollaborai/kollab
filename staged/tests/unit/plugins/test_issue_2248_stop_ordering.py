"""The stop-ordering regression must tolerate scheduling delays."""

from types import SimpleNamespace

from unit.plugins import test_service_stopping


def test_stop_ordering_survives_elapsed_time_jumps(tmp_path, monkeypatch):
    real_time = test_service_stopping.time
    ticks = iter(range(0, 100000, 100))
    monkeypatch.setattr(
        test_service_stopping,
        "time",
        SimpleNamespace(monotonic=lambda: next(ticks), sleep=real_time.sleep),
    )

    test_service_stopping.test_stop_wins_when_wrapper_waits_for_registry_lock(tmp_path, monkeypatch)
