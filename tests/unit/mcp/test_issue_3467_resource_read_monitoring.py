"""Resource reads carry host-verified monitoring state to the browser."""

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_read_reports_unavailable_monitor_and_changes_during_read():
    class Connection:
        initialized = True
        capabilities = ["resources"]
        content_revision = "epoch:1"
        resource_notifications_available = False

        async def read_resource(self, _uri):
            self.content_revision = "epoch:2"
            return {"contents": [{"uri": "docs://guide", "text": "old"}],
                    "_kollab_resource_monitoring": True, "_kollab_content_changed": False}

    connection = Connection()
    integration = SimpleNamespace(server_connections={"one": connection})
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    result = await state.access_mcp_primitive("one", "read_resource", {"uri": "docs://guide"})
    assert result["_kollab_resource_monitoring"] is False
    assert result["_kollab_content_changed"] is True
