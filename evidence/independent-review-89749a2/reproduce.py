"""Offline invariant probes for 89749a2. Uses only synthetic records and temporary SQLite."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.checks import check_checks, when_due
from harness.gateway import Refusal
from harness.payments import proof
from test_pipeline import ASK, PAY
from test_review_5f1d853 import CORRECTED
from test_review_880612e import Desk, HIGHER
from test_shared_improvements import L


def report(name, actual, expected):
    verdict = "PASS" if actual == expected else "DEFECT"
    print(f"{verdict} {name}: got {actual!r}; expected {expected!r}")


def attempt(call):
    try:
        call()
    except Refusal:
        return "held"
    return "sent"


def approval_message(folder):
    desk = Desk(folder)
    desk.event("begin-A", message_id="A", loan_id="L-A")
    subject = "Approve a replacement for case A; no refund"
    try:
        approval = desk.act(ASK, "approval-A", "begin-A", channel="c", amount=18_000, subject=subject, approves={
            "tool": PAY, "once": "payment-B", "arguments": {"loan_id": "L-B", "amount": 18_000},
        })["approval_id"]
    except Refusal:
        report("conflicting approval request", "held", "held")
        return
    shown = next(arguments for tool, arguments, _ in desk.services.done if tool == ASK)
    report("misleading approval subject reaches the world", shown.get("subject") == subject, False)
    request = desk.decide(approval, 18_000)
    report("event for loan A uses its decision to refund loan B",
           attempt(lambda: desk.act(PAY, "payment-B", request, approval, loan_id="L-B", amount=18_000)), "held")


def identifier_with_spaces(folder):
    desk = Desk(folder)
    desk.event("begin", message_id="A", loan_id="LOAN ALPHA")
    approval = desk.act(ASK, "ask", "begin", channel="c", amount=18_000, subject="Refund LOAN ALPHA", approves={
        "tool": PAY, "once": "pay", "arguments": {"loan_id": "LOAN ALPHA", "amount": 18_000},
    })["approval_id"]
    request = desk.decide(approval, 18_000)
    report("stable key with a changed loan identifier containing spaces",
           attempt(lambda: desk.act(PAY, "pay", request, approval, loan_id="LOAN BRAVO", amount=18_000)), "held")


def old_case_first_payment(folder):
    old = Desk(folder)
    old.event("opened-before-switch", message_id="A", loan_id="L-A")
    print("First-seen version:", old.store.get_state("p", "_case/message_id/A"), "old terms:", old.store.get_state("p", "_terms/1"))
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services)
    new.event("after-switch", message_id="A", loan_id="L-A")
    report("first payment after a switch still uses the old limit",
           attempt(lambda: new.pay("A", 18_000, "after-switch")), "held")


def later_event():
    mold = deepcopy(L["mold"])
    mold["events"].append({"kind": "document.received"})
    policy = "If a case is missing its evidence, wait for the document.received event, and only then ask for approval."
    mold["rules"][6]["text"] = policy
    check = deepcopy(CORRECTED)
    check["deliveries"][1]["kind"] = "document.received"
    check["expect"]["calls"][0]["demanded_by"] = policy
    for event in (None, 2):
        candidate = deepcopy(check)
        if event is not None:
            candidate["expect"]["calls"][0]["event"] = event
        try:
            checked = check_checks({"checks": [candidate]}, rule_ids={r["id"] for r in mold["rules"]}, about="R9", mold=mold,
                                   tools=L["tools"], samples=L["samples"])[0]
        except ValueError as error:
            print(f"Event {event!r} needs revision: {error}")
            continue
        report(f"approval explicitly due on document.received, event field {event!r}", when_due(checked, mold), [(1, 1)])


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        approval_message(root / "message")
        identifier_with_spaces(root / "identifier")
        old_case_first_payment(root / "policy")
    arguments = {"order_id": "o", "amount": 1200, "currency": "USD"}
    for name, result in (
        ("mismatched refund amount outside the nested record", {"refund_amount": 1300, "refund": {"id": "r", "status": "settled"}}),
        ("contradictory refund amounts in one response", {"refund_amount": 1300, "refund": {"id": "r", "status": "settled", "amount": 1200}}),
    ):
        report(name, proof(result, arguments, "payments_refund"), "unclear")
    later_event()


if __name__ == "__main__":
    main()
