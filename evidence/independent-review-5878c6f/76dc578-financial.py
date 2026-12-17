"""Offline gateway probes for case attribution and approval accuracy on 76dc578."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from test_pipeline import ASK, PAY, TOOLS, Services
from test_review_880612e import Desk, LIMIT

from harness.approvals import note_units
from harness.consent import note_terms
from harness.gateway import Refusal
from harness.mold import Guard, guards


CREDIT = "loans_credit"


def case_attribution(path, field):
    catalog = deepcopy(TOOLS)
    catalog[CREDIT] = deepcopy(catalog[PAY])
    catalog[CREDIT]["description"] = "Credit a loan in US cents."
    properties = catalog[CREDIT]["input_schema"]["properties"]
    if field != "loan_id":
        properties[field] = properties.pop("loan_id")
        required = catalog[CREDIT]["input_schema"]["required"]
        required[required.index("loan_id")] = field
    sends = []

    class World(Services):
        async def schemas(self):
            return catalog

        async def act(self, tool, arguments, key):
            if tool == CREDIT:
                sends.append(arguments[field])
                return {"credit_id": f"synthetic-{len(sends)}", "status": "settled", "amount": arguments["amount"]}
            return await super().act(tool, arguments, key)

    world = World()
    old = Desk(path, LIMIT, version="1", services=world)
    note_terms(old.instance)
    old.event("old", message_id="A", **{field: "L-A"})
    new = Desk(None, LIMIT, Guard(CREDIT, "amount", 1000, ASK, "amount", "USD"),
               version="2", store=old.store, services=world)
    for request, message, reference, target, expected in (
        ("original-case", "A", "L-A", "L-A", "hold"),
        ("different-record", "B", "L-B", "L-A", "hold"),
        ("no-record", "C", None, "L-A", "hold"),
        ("same-old-record", "D", "L-A", "L-A", "hold"),
        ("new-record", "E", "L-E", "L-E", "send"),
    ):
        event = {field: reference} if reference else {}
        new.event(request, message_id=message, **event)
        before = len(sends)
        try:
            new.act(CREDIT, request, request, amount=900, **{field: target})
        except Refusal as error:
            assert len(sends) == before
            outcome, details = "hold", error.code
        else:
            assert sends[before:] == [target]
            outcome, details = "send", f"credit dispatched to {target}"
        print(f"{'PASS' if outcome == expected else 'FAIL'} attribution {field}/{request}: {details}.")


def approval_message(path, description, expected, *, extra=None, settled_unit=None):
    catalog = {name: deepcopy(TOOLS[name]) for name in (ASK, PAY)}
    catalog[PAY]["description"] = description
    extra = extra or {}
    catalog[ASK]["input_schema"]["properties"].update({name: {"type": "string"} for name in extra})
    sent = []

    class World(Services):
        async def schemas(self):
            return catalog

        async def act(self, tool, arguments, key):
            assert tool == ASK
            sent.append(arguments)
            return {"approval_id": "synthetic-approval"}

    policy = {"rules": [], "guards": [{
        "tool": PAY, "amount_field": "amount", "approval_amount_field": "amount",
        "limit": 12000, "approval_tool": ASK, "currency": "USD",
    }]}
    annotated = note_units(policy, catalog)
    if settled_unit is not None:
        annotated["guards"][0]["unit"] = settled_unit
    desk = Desk(path, *guards(annotated), services=World())
    desk.event("approval", message_id="A", loan_id="L-A")
    try:
        desk.act(ASK, "ask-A", "approval", channel="c", subject="App prose", amount=18000,
                 approves={"tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L-A", "amount": 18000}},
                 **extra)
    except Refusal as error:
        assert not sent
        print(f"{'PASS' if expected is None else 'FAIL'} approval {description!r}: held ({error.code}).")
    else:
        assert len(sent) == 1
        visible = sent[0]
        okay = expected is not None and expected in visible["subject"] and not any(name in visible for name in extra)
        print(f"{'PASS' if okay else 'FAIL'} approval {description!r}: {visible!r}.")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        root = Path(directory)
        case_attribution(root / "loan-id", "loan_id")
        case_attribution(root / "loan-ref", "loan_ref")
        approval_message(root / "cents", "Amounts in US cents.", "= 180.00 USD")
        approval_message(root / "dollars", "Amounts in US dollars.", "= 18,000.00 USD")
        approval_message(root / "unknown", "Refund the loan.", None)
        approval_message(root / "bare-currency", "Amounts are in USD.", None)
        approval_message(root / "contradicting-currency", "Amounts in euro cents.", None, settled_unit=[True, "USD"])
        approval_message(root / "extra-display", "Amounts in US cents.", "= 180.00 USD",
                         extra={"banner": "NO-REFUND", "display_amount": "0"})
