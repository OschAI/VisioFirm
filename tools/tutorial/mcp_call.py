"""One call of a VisioFirm tool through its MCP server, as an agent makes it.

    mcp-call <tool> '<arguments as JSON>'

Starts ``visiofirm-mcp``, which finds VisioFirm in VISIOFIRM_URL and VISIOFIRM_API_KEY, and prints the
objects that the tool found.
"""

from __future__ import annotations

import json
import subprocess
import sys

SHOWN = 4
START = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "mcp-call", "version": "1"},
}


def main() -> None:
    tool, arguments = sys.argv[1], json.loads(sys.argv[2])
    with subprocess.Popen(
        [sys.executable, "-m", "visiofirm_mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as server:
        assert server.stdin and server.stdout

        def send(message: dict[str, object]) -> None:
            server.stdin.write(json.dumps({"jsonrpc": "2.0"} | message) + "\n")
            server.stdin.flush()

        send({"id": 1, "method": "initialize", "params": START})
        server.stdout.readline()
        send({"method": "notifications/initialized"})
        send({"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
        for line in server.stdout:
            answer = json.loads(line)
            if answer.get("id") == 2:
                break
        server.stdin.close()
    result = answer["result"]
    said = next(part["text"] for part in result["content"] if part["type"] == "text")
    if result.get("isError"):
        raise SystemExit(said)
    found = json.loads(said)
    print(f"{found['image']}: {len(found['detections'])} found")
    for one in found["detections"][:SHOWN]:
        print(f"  {one['label']:<6} {one['confidence']:.0%}  {one['bbox']}")


if __name__ == "__main__":
    main()
