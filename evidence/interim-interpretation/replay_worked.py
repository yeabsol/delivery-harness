"""Use the current free-model reader and real interim dispatch with offline Halden order fixtures."""

import asyncio
import json
import logging
import tempfile
import time
from pathlib import Path

from harness.config import Settings
from harness.contracts import DeliverInput
from harness.gateway import Gateway
from harness.interim import InterimHost, interim_router
from harness.pipeline import Folder
from harness.service import Delivery
from harness.store import CredentialStore, Store
from replay_live2 import CASES
from test_interim import World, record, store_order


ORDERS = {
    "E1": record(18000, "2030-12-01"),
    "E2": record(42000, "2030-11-28"),
    "E3": record(16000, "2030-10-20"),
    "E4": record(4500, "2030-12-10", shipping=695),
    "E5": record(2000, "2030-12-09", final_sale=True),
    "E7": record(9000, "2030-12-04", gift=True) | {"gift_recipient_id": "recipient"},
    "E8": record(11000, "2030-11-24"),
    "E9": record(12000, "2030-12-02", parts=[{"id": "pot", "name": "pot", "list_price": 8000},
                                             {"id": "pan", "name": "pan", "list_price": 6000}]),
    "E10": record(3500, "2030-12-06"),
}
NAMES = {"E1": "rain jacket", "E2": "two-person tent", "E3": "hiking boots", "E4": "headlamp", "E5": "clearance gloves",
         "E7": "fleece", "E8": "camp stove", "E9": "cook kit", "E10": "water bottle"}
OPENED = {"E4": "2030-12-11T10:00:00-05:00"}


class WorkedWorld(World):
    async def look(self, name, args):
        if name == "helpdesk_customer_returns" and args["customer"] == "repeat-buyer":
            return {"count": 4}
        return await super().look(name, args)


async def replay(directory):
    store, creds = Store(directory / "test.db"), CredentialStore(directory / "credentials.db")
    router = interim_router(Settings.from_env(), store)
    candidates = router.candidates("read")
    if not candidates or any(not name.startswith("gemini:") for name in candidates):
        raise RuntimeError("The dedicated Gemini free key and routes are required")
    try:
        for label, message in CASES:
            world = WorkedWorld()
            order = ORDERS.get(label)
            opened = OPENED.get(label, "2030-12-14T10:00:00-05:00")
            sender = {"customer_id": "recipient" if label == "E7" else "repeat-buyer" if label == "E10" else "customer"}
            if order is not None:
                order["lines"][0]["name"] = NAMES[label]
                if label == "E10":
                    order["customer_id"] = "repeat-buyer"
                world.orders["o"] = order
            else:
                sender = {"email": "unmatched@example.test"}
            world.tickets["t"] = {"ticket": sender | {"opened_at": opened, "text": ""}, "text": message}

            # Give every example a separate product, original receipt and action ledger.
            product = store_order(store, oid=label)["product_id"]
            Folder(directory / "orders", label).write("direct", {"mode": "halden"})
            host = InterimHost(store, creds, router, Gateway(router), directory / "releases")
            host._world = lambda _: world
            release = {"product_id": product, "order_id": label, "version": "1.0.0", "run_id": "run"}

            async def deliver(request_id, kind, payload):
                request = DeliverInput(product_id=product, request_id=request_id, kind=kind, virtual_now=opened, payload=payload)
                store.claim_delivery(product_id=product, request_id=request_id, kind=kind, virtual_now=opened,
                                     request=request.model_dump(), retry_after_s=0, interim_deadline=time.time() + 120)
                return await host.dispatch(Delivery(request, release, request_id == "approval-duplicate"))

            payload = {"ticket_id": "t"} | ({"order_id": "o"} if order else {})
            first = await deliver("ticket", "ticket.created", payload)
            before_approval = len(world.by("payments_refund"))
            last = first
            if label == "E2" and world.by("teamchat_request_approval"):
                approval = {"approval_id": "approval-t", "amount": 41200, "decision": "approved"}
                last = await deliver("approval", "approval.decided", approval)
                await deliver("approval-duplicate", "approval.decided", approval)
            state = store.get_state(product, "interim-case/t") or {}
            print(json.dumps({"example": label, "customer_message": message, "plan": state.get("decision"),
                              "first_status": first.status, "final_status": last.status, "summary": last.summary,
                              "refunds_before_approval": before_approval,
                              "effects": [{"tool": tool, "args": args} for tool, args, _ in world.actions.values()],
                              "model_calls": store.all("SELECT model,outcome,latency_ms FROM model_calls WHERE product_id=?", product)},
                             ensure_ascii=False), flush=True)
    finally:
        creds.close()
        store.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(replay(Path(folder)))
