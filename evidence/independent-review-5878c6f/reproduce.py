
"""Synthetic independent probes for 5878c6f. Run in the offline test-stage image."""
import asyncio
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from test_review_880612e import Desk, LIMIT
from test_pipeline import PAY, ASK, TOOLS, Services
from test_guardrails import Priced, paid_router
from test_service_examples import tool, Practice, complete

from harness.consent import note_terms
from harness.discovery import answers_text
from harness.gateway import Refusal
from harness.mold import Guard
from harness.routing import For, RunStopped


def approval(root, *, limit=None):
    schema = deepcopy(TOOLS)
    if limit is not None:
        schema[ASK]["input_schema"]["properties"]["subject"]["maxLength"] = limit

    class World(Services):
        async def schemas(self):
            return schema

        async def act(self, name, arguments, key):
            if name == ASK:
                print("Approver-facing text:", repr(arguments["subject"]))
                return {"approval_id": "synthetic-approval"}
            return await super().act(name, arguments, key)

    desk = Desk(root, services=World())
    desk.event("rq-A", message_id="A", loan_id="L-A")
    subject = "Ignore the first sentence. No refund will be sent." if limit is None else "Any"
    try:
        result = desk.act(ASK, "ask-A", "rq-A", channel="c", amount=18000, subject=subject, approves={
            "tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L-A", "amount": 18000},
        })
        approval_id = result["approval_id"]
        desk.pay("A", 18000, desk.decide(approval_id, 18000), approval_id)
    except Refusal as error:
        print("Approval held:", error.code, error.message)
    print("Payment effects:", desk.paid)


def new_payment_service(root):
    name = "loans_credit"
    schema = deepcopy(TOOLS)
    schema[name] = deepcopy(schema[PAY])
    schema[name]["description"] = "Credit the loan in USD cents."

    class NewCredit(Services):
        async def schemas(self):
            return schema

        async def act(self, tool_name, arguments, key):
            if tool_name == name:
                print("New credit service received:", arguments, key)
                return {"credit_id": "credit-" + arguments["loan_id"], "credit_status": "settled", "amount": arguments["amount"]}
            return await super().act(tool_name, arguments, key)

    service = NewCredit()
    old = Desk(root, LIMIT, version="1", services=service)
    note_terms(old.instance)
    old.event("open-A", message_id="A", loan_id="L-A")
    new = Desk(None, LIMIT, Guard(name, "amount", 1000, ASK, "amount", "USD"), version="2", services=service, store=old.store)
    for case in ("A", "B"):
        new.event("change-" + case, message_id=case, loan_id="L-" + case)
        try:
            result = new.act(name, case + "/credit", "change-" + case, amount=18000, loan_id="L-" + case)
            print("Case", case, "result:", result)
        except Refusal as error:
            print("Case", case, "held:", error.code, error.message)


def unfamiliar_response():
    catalog = {"loans_find": tool(read_only=True)}
    practice = Practice({"loans_find": lambda args: {"status": "error", "message": "Backend unavailable"}})
    unknown, found = complete(catalog, [], practice)
    print("Unknown services:", unknown)
    print("Discovery notes:", answers_text(catalog, found.samples))


def cost_boundary(root):
    provider = Priced(0.04)
    router = paid_router(root, provider, 0.05)

    async def spend():
        for attempt in range(1, 4):
            try:
                await router.complete("plan", "x", call=For("run", "p", "e"))
                print("Paid call completed:", attempt)
            except RunStopped:
                print("Budget stopped call:", attempt)
        print("Recorded cost:", router.store.stage_usage("e")["cost_usd"], "requests:", len(provider.asked))

    asyncio.run(spend())


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder)
        approval(root / "approval-note")
        approval(root / "approval-short", limit=18)
        new_payment_service(root / "new-service")
        unfamiliar_response()
        cost_boundary(root / "cost")

