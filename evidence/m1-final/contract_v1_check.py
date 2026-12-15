"""Reproduces the differences between this code and the official Factory contract v1.

Offline and synthetic. Prints what the code does now next to what the contract says.
    docker run --rm -i --network none trp2-harness:test python - < evidence/m1-final/contract_v1_check.py
"""
import asyncio
import json
import sys
import tempfile
import time

sys.path.insert(0, "tests")
from support import running, signed_headers  # noqa: E402
from harness.contracts import DeliverOutput  # noqa: E402
from simhours_fake import new_delivery, new_order  # noqa: E402


def call(tool, arguments):
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode()


class App:
    seen = []

    async def dispatch(self, delivery):
        self.seen.append(delivery.duplicate_event)
        return DeliverOutput(request_id="", status="handled", served_by_version=None, summary="x" * 5000)


async def main():
    found = {}
    async with running(tempfile.mkdtemp(), dispatcher=App()) as r:
        order = new_order()
        body = call("submit_order", order)
        now = time.time()
        first = await r.raw(body, signed_headers(r.secret, body, webhook_id="msg_retry", at=now - 5))
        again = await r.raw(body, signed_headers(r.secret, body, webhook_id="msg_retry", at=now))
        found["retry: same webhook-id, new timestamp and signature"] = {
            "contract": "first result returned again", "now": [first.status_code, again.status_code]}
        product = first.json()["result"]["structuredContent"]["product_id"]

        status = await r.sim.data("order_status", {"order_id": order["order_id"]})
        none_yet = await r.sim.data("deliver", new_delivery(product))
        store = r.harness.store
        store.add_release(product_id=product, version="1.0.0", order_id=order["order_id"], run_id="local-run",
                          repo_url="https://example.invalid/r", commit_sha="a" * 40)
        store.mark_release_healthy(product, "1.0.0")
        store.activate_release(product, "1.0.0")
        live = await r.sim.data("order_status", {"order_id": order["order_id"]})
        found["order_status.release"] = {"contract": "string such as 1.0.0", "now": live["release"]}
        found["optional outputs with no value (contract does not say whether null is allowed)"] = {
            "order_status.release": status["release"], "deliver.served_by_version": none_yet["served_by_version"]}

        answer = None
        for request_id in ("r1", "r2"):
            answer = await r.sim.data("deliver", new_delivery(
                product, request_id, kind="ticket.created", payload={"ticket_id": "T-1", "order_id": "O-1"}))
        found["same ticket.created under a new request_id"] = {
            "contract": "re-deliveries carry a new request_id", "now: marked as duplicate": App.seen}
        found["deliver.summary length"] = {"contract": "at most 2000", "now": len(answer["summary"])}
    print(json.dumps(found, indent=2))


asyncio.run(main())
