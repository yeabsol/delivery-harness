"""Reproduces the two failures Codex found in a2b0d55. Offline and synthetic.

    docker run --rm -i --network none <test image> python - < evidence/m1-relay-corrections/reproduce.py
"""
import asyncio
import json
import sys
import tempfile
import time

sys.path.insert(0, "tests")
import test_relay as t  # noqa: E402
from support import RecordingApp, new_delivery, new_order  # noqa: E402
from harness import relay as r  # noqa: E402

LATENCY = 0.4  # seconds for each call to the relay, as on a slow connection


class SlowRelay(t.FakeRelay):
    async def _tool(self, name, arguments):
        if name != "endpoint_inbox_next":
            await asyncio.sleep(LATENCY)
        return await super()._tool(name, arguments)


async def deadline(kind, age, limit):
    relay, app = SlowRelay(), RecordingApp(delay=2)
    async with relay.running(), t.harness_on(relay, tempfile.mkdtemp(), dispatcher=app) as harness:
        if kind == "health":
            real = harness.service.describe
            harness.service.describe = lambda: (time.sleep(0.1), real())[1]
            fields = {}
        else:
            from support import make_live
            order = new_order()
            harness.service.submit_order(__import__("harness.contracts", fromlist=["x"]).SubmitOrderInput(**order))
            make_live(harness.store, order["order_id"], "1.0.0")
            product = harness.store.order(order["order_id"])["product_id"]
            fields = t.layout_a("deliver", new_delivery(product))
        sent = time.time() - age
        relay.offer("m1", kind=kind, age_s=age, **fields)
        answer = await relay.answer("m1", 30)
        took = time.time() - sent
        return {"sent this long before it arrived": age, "limit": limit, "reply reached the relay after": round(took, 2),
                "in time": took <= limit, "reply": answer.get("error") or answer["output"].get("status", "describe")}


async def main():
    delivery = new_delivery("p")
    found = {"parser": {
        "an unrelated field hides the real call": r.read_call(
            {"message_id": "m", "kind": "call", "trace": {"last": "describe"}, "body": {"tool": "deliver", "input": delivery}}),
        "unrelated content starts a tool": r.read_call(
            {"message_id": "m", "kind": "call", "note": {"text": "deliver", "attached": delivery}}),
    } if hasattr(r, "read_call") else "read_call is gone"}
    found["parser"] = {k: None if v is None else {"would run": v[0]} for k, v in found["parser"].items()}
    found["deadlines"] = {"delivery": await deadline("call", 59.15, 60), "health": await deadline("health", 4.1, 5)}
    print(json.dumps(found, indent=2))


asyncio.run(main())
