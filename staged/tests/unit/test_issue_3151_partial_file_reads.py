import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.file_operations_executor import FileOperationsExecutor
from kollabor_agent.queue_processor import QueueProcessor
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_ai.context_service.service import ContextService


@pytest.fixture
def reader(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("".join(f"line-{i:03d} " + "é" * 100 + "\n" for i in range(200)), encoding="utf-8")
    service = ContextService(heavy_threshold_kb=1)
    bus = SimpleNamespace(get_service=lambda name: service)
    files = FileOperationsExecutor(workspace=tmp_path)
    files.event_bus = bus
    tools = ToolExecutor.__new__(ToolExecutor)
    tools.file_ops_executor = files
    tools.workspace = tmp_path
    queue = QueueProcessor.__new__(QueueProcessor)
    queue.event_bus = bus

    def read(**arguments):
        result = asyncio.run(tools._execute_file_operation({
            "type": "file_read", "id": "read-1", "file": str(path), **arguments,
        }))
        assert result.success, result.error
        return result

    def ingest(result):
        queue._ingest_tool_results([result], "message-1")

    return path, files, read, ingest


@pytest.mark.parametrize("first,second,expected", [
    ({"offset": 0, "limit": 100}, {"offset": 100, "limit": 100}, "line-100"),
    ({"lines": "1-100"}, {"lines": "101-200"}, "line-100"),
    ({"offset": 0, "limit": 100}, {}, "line-100"),
    ({}, {"offset": 100, "limit": 100}, "line-100"),
])
def test_ranges_survive_prior_read(reader, first, second, expected):
    _, files, read, ingest = reader
    files.max_read_lines = 0
    files.max_read_output_chars = 0
    ingest(read(**first))
    assert expected in read(**second).output


def test_capped_read_does_not_claim_the_whole_file(reader):
    _, files, read, ingest = reader
    files.max_read_lines = 100
    files.max_read_output_chars = 0
    first = read()
    assert "truncated" in first.output
    ingest(first)
    assert "line-100" in read(offset=100, limit=50).output
    assert "line-000" in read().output


def test_full_reads_still_deduplicate_and_ranges_bypass_changed_file(reader):
    path, files, read, ingest = reader
    files.max_read_lines = 0
    files.max_read_output_chars = 0
    ingest(read())
    assert "stale hit" in read().output
    path.write_text(path.read_text(encoding="utf-8").replace("line-100", "changed-100"), encoding="utf-8")
    assert "changed-100" in read(offset=100, limit=1).output
