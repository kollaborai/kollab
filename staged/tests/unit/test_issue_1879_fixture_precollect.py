"""The leak check blames a test only for what that test leaves open (#1879).

An earlier test on the same worker can leave a connection that only garbage
collection frees. CI saw no_unclosed_resources fail an unrelated test with
"unclosed database in <sqlite3.Connection ...>" for exactly that reason.
"""

import gc
import sqlite3


def _leave_a_connection_for_gc():
    """Leave an open connection that only a garbage collection pass can free."""
    cycle = [sqlite3.connect(":memory:")]
    cycle.append(cycle)


def test_an_earlier_tests_leftover_is_not_this_tests_leak(request):
    gc.disable()  # keep the leftover around until the fixture starts
    try:
        _leave_a_connection_for_gc()
        request.getfixturevalue("no_unclosed_resources")
    finally:
        gc.enable()
    # This test opens nothing, so the check after it must pass.
