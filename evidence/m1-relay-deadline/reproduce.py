"""Which timeouts do the relay calls get near and after the deadline? Offline; nothing is sent.

    docker run --rm -i --network none <test image> python - < evidence/m1-relay-deadline/reproduce.py
"""
import asyncio, json, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, "tests")
import support  # noqa: F401
from datetime import datetime, timezone
from harness import relay as r

async def case(left):
    inbox = r.RelayInbox(Path(tempfile.mkdtemp()) / "i.sqlite3")
    worker, calls = r.Relay("http://127.0.0.1:1", lambda: "k", None, inbox, base_pause_s=0.01), []
    due = time.time() + left
    async def send(tool, arguments, timeout_s, *, fresh):
        calls.append({"call": tool, "seconds left": round(due - time.time(), 2), "timeout": round(timeout_s, 2)})
        return {"acked": True} if tool.endswith("ack") else {"status": "accepted"}
    worker._send = send
    inbox.keep("m1", "health", {"message_id": "m1", "kind": "health", "tool": "describe", "args": {},
                                "deadline": datetime.fromtimestamp(due, timezone.utc).isoformat()})
    inbox.keep_reply("m1", {"output": {}})
    await worker._handle("m1")
    return calls
print(json.dumps({"120 ms left": asyncio.run(case(0.12)), "expired 1 s ago": asyncio.run(case(-1))}, indent=1))
