"""Persistence contract regression: independent scratchpad writers share a lock."""

from concurrent.futures import ThreadPoolExecutor

from plugins.hub.scratchpad import Scratchpad


def test_independent_scratchpads_preserve_concurrent_appends(tmp_path):
    path = tmp_path / "vault"
    path.mkdir()
    writers = [Scratchpad(path) for _ in range(8)]
    entries = [f"writer-{index}" for index in range(len(writers))]

    with ThreadPoolExecutor(max_workers=len(writers)) as pool:
        list(pool.map(lambda pair: pair[0].append(pair[1]), zip(writers, entries)))

    saved = Scratchpad(path).get()
    assert all(entry in saved for entry in entries)
