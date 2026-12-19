"""The running app: one address for health and one for events. Supplied by the harness; do not edit."""

from __future__ import annotations

import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import logic
from .kit import Unavailable, context_from_environment

VERSION = os.environ.get("APP_VERSION", "")


class Door(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send(200 if self.path == "/health" else 404, {"status": "ok", "version": VERSION})

    def do_POST(self) -> None:
        event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            answer = logic.handle(event, context_from_environment(event))
            if not isinstance(answer, dict) or answer.get("status") not in ("handled", "deferred", "rejected"):
                raise TypeError("handle() must return handled(...), deferred(...) or rejected(...)")
            self._send(200, {"status": answer["status"], "summary": str(answer.get("summary", ""))})
        except Unavailable as error:
            self._send(503, {"error": str(error)})
        except Exception as error:
            last = traceback.extract_tb(error.__traceback__)[-1]
            self._send(500, {"error": f"{type(error).__name__}: {error} ({os.path.basename(last.filename)}:{last.lineno})"})

    def log_message(self, *_) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["APP_PORT"])), Door).serve_forever()
