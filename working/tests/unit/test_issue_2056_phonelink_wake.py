from kollabor_engine.phonelink_events import normalize_phone_diagnostic


def test_wake_probe_is_an_accepted_phone_diagnostic():
    assert normalize_phone_diagnostic({"event": "wake_probe"}) == {
        "event": "wake_probe"
    }
