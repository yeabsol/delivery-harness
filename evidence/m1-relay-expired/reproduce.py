"""A message is settled as expired and then offered again. Which relay calls follow? Offline; nothing is sent.

    docker run --rm -i --network none <test image> python - < evidence/m1-relay-expired/reproduce.py
"""
import asyncio, json, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, "tests")
import support  # noqa: F401
from harness import relay as r

async def main():
    inbox = r.RelayInbox(Path(tempfile.mkdtemp()) / "i.sqlite3")
    worker, calls = r.Relay("http://127.0.0.1:1", lambda: "k", None, inbox, base_pause_s=0.01), []
    async def send(tool, arguments, timeout_s, *, fresh):
        calls.append({"call": tool, "timeout": round(timeout_s, 1)})
        return {"acked": True} if tool.endswith("ack") else {"status": "expired"}
    worker._send = send
    item = {"message_id": "m1", "kind": "health", "tool": "describe", "args": {},
            "deadline": datetime.fromtimestamp(time.time() - 1, timezone.utc).isoformat()}
    inbox.keep("m1", "health", item)
    inbox.keep_reply("m1", {"output": {"stored": "first"}})
    found = {}
    for step in ("first offer", "offered again"):
        calls.clear()
        worker._receive(item)
        await asyncio.gather(*worker._tasks.values())
        found[step] = {"relay calls": list(calls), "settled as": inbox.message("m1")["settled_as"]}
    print(json.dumps(found, indent=1))
asyncio.run(main())
