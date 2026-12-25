"""Local synthetic stdio JSON-RPC server for the W0 session."""

import json
import sys


def handle(request):
    method = request["method"]
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "w0-synthetic", "version": "1"},
        }
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": "synthetic_echo",
                    "description": "Return the supplied fixture payload",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"nested": {"type": "object"}},
                        "required": ["nested"],
                    },
                }
            ]
        }
    if method == "tools/call":
        assert request["params"]["name"] == "synthetic_echo"
        assert "otel" not in request and "otel" not in request["params"]
        nested = request["params"]["arguments"]["nested"]
        return {"content": [{"type": "text", "text": json.dumps(nested, sort_keys=True)}], "isError": False}
    raise ValueError(f"unexpected synthetic method: {method}")


for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    if request.get("method") == "server/discover":
        response = {
            "jsonrpc": "2.0", "id": request["id"],
            "error": {"code": -32601, "message": "Method not found"},
        }
        print(json.dumps(response), flush=True)
        continue
    response = {"jsonrpc": "2.0", "id": request["id"], "result": handle(request)}
    print(json.dumps(response), flush=True)
