"""Can Aider run with nobody at the keyboard? Uses an imitated model, so it proves the tool, not a model.

    python scripts/probe_aider.py            (in an environment where `aider` is installed)
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

EDIT = "greeting.py\n```\ndef greet():\n    return \"hello, harness\"\n```\n"
calls: list[dict] = []


class ImitatedModel(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        calls.append({"path": self.path, "model": body.get("model"), "messages": len(body.get("messages", []))})
        data = json.dumps({"id": "x", "object": "chat.completion", "created": int(time.time()), "model": body["model"],
                           "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": EDIT}}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main() -> dict:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ImitatedModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as folder:
        work, home = Path(folder) / "work", Path(folder) / "home"
        work.mkdir(), home.mkdir()
        target = work / "greeting.py"
        target.write_text('def greet():\n    return "hello"\n')
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENAI_API_KEY": "not-a-real-key",
               "OPENAI_API_BASE": f"http://127.0.0.1:{server.server_port}/v1"}
        version = subprocess.run(["aider", "--version"], env=env, capture_output=True, text=True, timeout=120).stdout.strip()
        started = time.monotonic()
        done = subprocess.run(
            ["aider", "--model", "openai/imitated", "--edit-format", "whole", "--yes-always", "--no-git", "--no-stream",
             "--no-auto-lint", "--no-check-update", "--no-show-model-warnings", "--no-show-release-notes",
             "--analytics-disable", "--no-detect-urls", "--no-suggest-shell-commands", "--map-tokens", "0", "--message",
             "Make greet return 'hello, harness'.", "greeting.py"],
            cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
        edited = "hello, harness" in target.read_text()
    return {"live_model": False, "tool": version, "exit_code": done.returncode, "file_edited": edited,
            "seconds": round(time.monotonic() - started, 1), "model_calls": calls,
            "result": "PASS" if edited and done.returncode == 0 else "FAIL", "output_tail": done.stdout[-400:] + done.stderr[-400:]}


if __name__ == "__main__":
    report = main()
    print(json.dumps(report, indent=2))
    sys.exit(report["result"] != "PASS")
