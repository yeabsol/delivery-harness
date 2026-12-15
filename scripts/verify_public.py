"""Check a running front door from the outside, then check that a restart loses nothing.

    python scripts/verify_public.py before <base url> <state file>
    python scripts/verify_public.py after  <base url> <state file>       (after killing and starting the harness)
"""

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx2
from simhours_fake import FakeSimHours, new_delivery, new_order, rehearse, signed_headers

PING = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "describe", "arguments": {}}}).encode()
HEADERS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


async def main(phase: str, base: str, state: Path) -> dict:
    secret = os.environ["HARNESS_REGISTRATION_SECRET"]
    sim = FakeSimHours(base + "/mcp", secret)
    report = {"phase": phase, "base": base, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "checks": {}}
    async with httpx2.AsyncClient(timeout=30) as http:
        async def post(headers):
            return (await http.post(base + "/mcp", content=PING, headers=HEADERS | headers)).status_code
        if phase == "before":
            signed = signed_headers(secret, PING)
            report["checks"] |= {
                "health is 200": (await http.get(base + "/healthz")).status_code == 200,
                "unsigned is 401": await post({}) == 401,
                "stale is 401": await post(signed_headers(secret, PING, at=time.time() - 400)) == 401,
                "foreign origin is 403": await post(signed | {"origin": "https://foreign.example"}) == 403,
                "signed is 200": await post(signed) == 200,
                "repeated webhook-id is 409": await post(signed) == 409,
                "other paths are closed": (await http.get(base + "/data/state/harness.sqlite3")).status_code == 401,
            }
            report["rehearsal"] = await rehearse(base + "/mcp", secret)
            report["checks"]["rehearsal passes"] = report["rehearsal"]["result"] == "PASS"
            order = new_order()
            answer = await sim.data("submit_order", order)
            delivery = new_delivery(answer["product_id"])
            state.write_text(json.dumps({"order": order, "answer": answer, "delivery": delivery,
                                         "delivered": await sim.data("deliver", delivery), "signed": signed}))
        else:
            saved = json.loads(state.read_text())
            report["checks"] |= {
                "repeated order is the same order": await sim.data("submit_order", saved["order"]) == saved["answer"],
                "repeated request has the same answer": await sim.data("deliver", saved["delivery"]) == saved["delivered"],
                "old webhook-id is still refused": await post(saved["signed"]) == 409,
            }
    report["result"] = "PASS" if all(report["checks"].values()) else "FAIL"
    return report


if __name__ == "__main__":
    result = asyncio.run(main(sys.argv[1], sys.argv[2].rstrip("/"), Path(sys.argv[3])))
    print(json.dumps(result, indent=2))
    sys.exit(result["result"] != "PASS")
