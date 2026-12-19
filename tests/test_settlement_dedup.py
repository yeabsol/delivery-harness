"""Settlements keep one durable delivery across relay notification IDs."""

import asyncio
import json

from support import RecordingApp, make_live, new_order, running
from test_relay import until


def test_settlement_uses_the_refund_id_across_webhooks_and_restart(tmp_path):
    first_app, restarted_app = RecordingApp(), RecordingApp()

    async def go():
        order = new_order()
        run = order["run_id"]
        at = order["virtual_now"]

        def send(harness, webhook_id, refund_id):
            return harness.relay._accept_webhook({
                "run_id": run, "webhook_id": webhook_id,
                "body": {"type": "refund.settled", "timestamp": at, "data": {
                    "refund_id": refund_id, "order_id": "order-1", "amount": 100, "status": "settled",
                }},
            })

        async with running(tmp_path, dispatcher=first_app) as r:
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            first = send(r.harness, "one", "refund-a")
            assert first == send(r.harness, "two", "refund-a") == {"output": {}}
            await until(lambda: len(first_app.seen) >= 1)
            original = r.harness.store.delivery(product, "webhook:one")
            assert original["state"] == "done" and json.loads(original["response_json"])["summary"] == "run 1"
            assert r.harness.store.delivery(product, "webhook:two") is None
            secret = r.secret

        async with running(tmp_path, secret, dispatcher=restarted_app) as r:
            assert send(r.harness, "three", "refund-a") == first
            assert send(r.harness, "four", "refund-b") == first
            assert send(r.harness, "two", "refund-c") == first  # reused notification ID also retains the first receipt
            await until(lambda: len(restarted_app.seen) >= 1)
            assert r.harness.store.delivery(product, "webhook:one") == original
            assert r.harness.store.delivery(product, "webhook:three") is None

    asyncio.run(go())
    assert [d.request.payload["refund_id"] for d in first_app.seen] == ["refund-a"]
    assert [d.request.payload["refund_id"] for d in restarted_app.seen] == ["refund-b"]

def test_settlement_reuses_an_outcome_recorded_before_the_upgrade(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            store = r.harness.store
            original = "webhook:legacy"
            payload = {"refund_id": "refund-a", "order_id": "order-1", "amount": 100, "status": "settled"}
            request = {"product_id": product, "request_id": original, "kind": "refund.settled",
                       "virtual_now": order["virtual_now"], "payload": payload}
            store.claim_delivery(product_id=product, request_id=original, kind="refund.settled",
                                 virtual_now=order["virtual_now"], request=request, retry_after_s=60)
            outcome = {"request_id": original, "status": "handled", "served_by_version": "1", "summary": "original"}
            store.finish_delivery(product, original, outcome)
            r.harness.service.accept_webhook(order["run_id"], "new", "refund.settled", payload, order["virtual_now"])
            assert json.loads(store.delivery(product, original)["response_json"]) == outcome
            assert store.delivery(product, "webhook:new") is None

    asyncio.run(go())
    assert not app.seen
