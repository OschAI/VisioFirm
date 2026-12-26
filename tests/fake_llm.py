"""A scripted OpenAI-compatible endpoint, for testing the chat loop without a model.

Each ``/v1/chat/completions`` call pops the next scripted reply: either text
(``{"text": "..."}``) or tool calls (``{"tools": [(name, arguments), ...]}``),
whose ids ``"ids"`` can set, as some endpoints repeat them or give none.
``{"body": {...}}`` is a whole answer of another shape.
Every request body is kept in ``requests`` so tests can check what the agent
loop sent (system prompt, tool schemas, image messages).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FakeLLM:
    def __init__(self, models: tuple[str, ...] = ("fake-vision",), port: int = 0) -> None:
        self.script: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []
        self.models = models
        self.api_keys: list[str | None] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _json(self, status: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/models"):
                    self._json(
                        200, {"object": "list", "data": [{"id": m, "object": "model"} for m in owner.models]}
                    )
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path.endswith("/_script"):
                    # Browser tests script the model from outside the process.
                    owner.script[:] = [
                        {**r, "tools": [tuple(t) for t in r.get("tools", [])]} if "tools" in r else r
                        for r in body
                    ]
                    self._json(200, {"queued": len(owner.script)})
                    return
                owner.requests.append(body)
                auth = self.headers.get("Authorization")
                owner.api_keys.append(auth[7:] if auth else None)
                if not owner.script:
                    reply: dict[str, Any] = {"text": "ready"}
                else:
                    reply = owner.script.pop(0)
                if "error" in reply:
                    self._json(reply.get("status", 500), {"error": {"message": reply["error"]}})
                    return
                if "body" in reply:
                    self._json(200, reply["body"])
                    return
                message: dict[str, Any] = {"role": "assistant", "content": reply.get("text")}
                if reply.get("tools"):
                    ids = reply.get("ids") or [
                        f"call_{len(owner.requests)}_{i}" for i in range(len(reply["tools"]))
                    ]
                    message["tool_calls"] = [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments)},
                        }
                        for call_id, (name, arguments) in zip(ids, reply["tools"], strict=True)
                    ]
                self._json(
                    200,
                    {
                        "id": "cmpl",
                        "object": "chat.completion",
                        "model": body.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "message": message,
                                "finish_reason": "tool_calls" if reply.get("tools") else "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
                    },
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def __enter__(self) -> FakeLLM:
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
