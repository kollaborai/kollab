"""Shared W0 no-op facade used before importing the real CLI in child probes."""

NOOP_FACADE_SOURCE = r'''
import sys, types
m = types.ModuleType("kollabor_telemetry")
class _Noop:
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def add(self, *args, **kwargs): return None
    def record(self, *args, **kwargs): return None
def _noop(*args, **kwargs): return _Noop()
m.enabled = lambda: False
m.span = m.start_span = m.counter = m.histogram = m.flush_and_shutdown = _noop
sys.modules["kollabor_telemetry"] = m
'''
