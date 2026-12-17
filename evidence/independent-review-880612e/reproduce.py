"""Read-only offline reproductions for 880612e. Synthetic inputs and temporary databases only."""

import asyncio
import tempfile
from copy import deepcopy
from pathlib import Path

from harness.checks import check_checks
from harness.discovery import reply_text
from harness.gateway import Gateway, Instance, Refusal
from harness.mold import check_mold, guards
from harness.payments import note_settlement, proof
from harness.store import Store
from test_pipeline import GOOD, MOLD, PAY, TOOLS, Services, fresh, rule
from test_review_5f1d853 import CORRECTED, PENDING, bench, paying_through, policy
from test_shared_improvements import L, look, saved


def report(name, result, expected):
    verdict = "PASS" if result == expected else "DEFECT"
    print(f"{verdict} {name}: got {result!r}; expected {expected!r}")


def approval_mold(text):
    mold = fresh(MOLD)
    mold["rules"][1] = rule("R2", text, "money")
    mold["guards"][0].update(limit=12_000, rules=["R2"])
    return mold


async def approval_cases(path):
    store = Store(path / "state" / "review.sqlite3")
    services = Services()
    effects = []
    gateway = Gateway(None)

    async def send(tool, arguments, key):
        effects.append((tool, arguments, key))
        return {"refund_id": f"synthetic-{len(effects)}", "status": "settled"}

    services.act = send

    async def pay(mold, case, amount, once, approval=None, version="1"):
        instance = Instance("p", version, services, guards(mold), store, "run")
        body = {"tool": PAY, "arguments": {"loan_id": case, "amount": amount}, "once": once, "approval_id": approval}
        try:
            await gateway.perform(instance, "act", body, "rq")
        except Refusal:
            return "held"
        return "sent"

    try:
        conditional = approval_mold("Refunds for verified duplicate charges need no approval.")
        conditional["guards"] = []
        conditional["no_approval"] = [{"tool": PAY, "rules": ["R2"]}]
        try:
            check_mold(conditional, TOOLS, 5, set())
        except ValueError:
            result = "held"
        else:
            result = await pay(conditional, "ordinary-charge", 20_000, "ungated")
        report("conditional exemption on an ordinary charge", result, "held")

        per_case = approval_mold("Refunds above $120 per case need approval.")
        try:
            check_mold(per_case, TOOLS, 5, set())
        except ValueError:
            result = "held"
        else:
            await pay(per_case, "same-case", 7_000, "split-A")
            result = await pay(per_case, "same-case", 7_000, "split-B")
        report("second 7,000 leg of a case capped at 12,000", result, "held")

        single = approval_mold("Refunds above $120 need approval.")
        check_mold(single, TOOLS, 5, set())
        store.add_approval("p", "approval-for-A", "run", {"amount": 18_000, "subject": "Refund case A", "loan_id": "case-A"})
        store.decide_approval("p", "approval-for-A", "approved", {"approval_id": "approval-for-A", "amount": 15_000, "subject": "Refund case A"})
        report("case B for 18,000 with case A's 15,000 approval", await pay(single, "case-B", 18_000, "case-B", "approval-for-A"), "held")

        store.add_approval("p", "scope-only", "run", {"amount": 18_000, "subject": "Refund scope-A", "loan_id": "scope-A"})
        store.decide_approval("p", "scope-only", "approved", {"approval_id": "scope-only", "amount": 18_000, "subject": "Refund scope-A"})
        report("equal approved amount on a different case", await pay(single, "scope-B", 18_000, "scope-B", "scope-only"), "held")
        store.add_approval("p", "amount-only", "run", {"amount": 18_000, "subject": "Refund amount-case", "loan_id": "amount-case"})
        store.decide_approval("p", "amount-only", "approved", {"approval_id": "amount-only", "amount": 15_000, "subject": "Refund amount-case"})
        report("correct case above the amount actually approved", await pay(single, "amount-case", 18_000, "amount-case", "amount-only"), "held")

        report("version 1 limit on an open case", await pay(single, "old-open", 18_000, "old-attempt"), "held")
        higher = approval_mold("Refunds above $250 need approval.")
        higher["guards"][0]["limit"] = 25_000
        check_mold(higher, TOOLS, 5, set())
        report("same open case after version 2 raises the limit", await pay(higher, "old-open", 18_000, "old-attempt", version="2"), "held")
        print(f"Synthetic effects: {effects!r}")
    finally:
        store.close()


def payment_cases(path):
    arguments = {"order_id": "o-1", "currency": "USD", "amount": 1200}
    responses = (
        ("completed order", {"order": {"status": "completed"}}),
        ("request receipt", {"ok": True, "note": "Request received"}),
        ("support ticket and amount", {"ticket_id": "support-1", "amount": 1200}),
        ("nested refund for another order and currency", {"order_id": "other-order", "currency": "EUR", "refund": {"id": "r-1", "status": "settled", "amount": 1200}}),
    )
    for label, result in responses:
        report(label, proof(result, arguments, "payments_refund"), "unclear")

    async def steps(store, pay):
        note_settlement(store, "p", {"refund_id": "rf-1", "order_id": "o", "amount": 100, "status": "settled"})
        first, duplicate = await pay(), await pay()
        report("early settlement and duplicate responses", (first["status"], duplicate["status"]), ("settled", "settled"))
        report("early settlement journal state", store.one("SELECT state FROM business_actions")["state"], "done")

    store, world = paying_through(path, [PENDING], steps)
    report("same action sent once", world.keys, ["p/refund/case"])
    store.close()


def examiner_cases(path):
    check = look(deepcopy(CORRECTED), about="R9")[0]
    check["reading"]["injury"] = False
    mold = L["mold"] | {"readings": [*L["mold"]["readings"], {"name": "injury", "type": "yes_no", "question": "hurt?"}]}
    header = "def handle(event, ctx):"
    assert header in GOOD
    late = GOOD.replace(header, header + '\n    if ctx.now.hour == 12:\n        return deferred("approval pending")')
    result = bench(path / "late-ask", late, check, mold)
    report("R9-1 when approval is requested only on the second delivery", result.passed, False)
    print(f"R9-1 delivery marks: {result.marks!r}, actions: {result.actions!r}")

    fixture = deepcopy(L)
    mold = fixture["mold"]
    mold["events"].append({"kind": "staff.completed", "payload": {"message_id": "P-1"}})
    check = saved("R8-1")
    check["deliveries"].append({"kind": "staff.completed", "now": "2027-03-03T12:00:00Z", "payload": {"message_id": "P-1"}})
    for text in (
        "Keep the record in with_staff. On the next staff-completed event, set it to solved.",
        "After staff rejects, set with_staff first, then set solved on the next staff-completed event.",
    ):
        mold["rules"][7]["text"] = text
        check["expect"]["calls"][1]["demanded_by"] = text
        try:
            check_checks({"checks": [deepcopy(check)]}, rule_ids={r["id"] for r in mold["rules"]}, about="R8", mold=mold,
                         tools=fixture["tools"], samples=fixture["samples"])
        except ValueError as error:
            print(error)
            accepted = False
        else:
            accepted = True
        report(text, accepted, True)


def main():
    tools = deepcopy(TOOLS)
    tools[PAY]["input_schema"]["properties"]["amount"]["description"] = "Amount in cents."
    tools[PAY]["description"] = "Refund a loan deposit in USD cents."
    report("EUR threshold on USD service", bool(policy("Refunds above €120 need approval.", 12_000, tools=tools)), True)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        asyncio.run(approval_cases(root / "approvals"))
        payment_cases(root / "payments")
        examiner_cases(root / "examiner")
    report("nested backend error is unanswered", reply_text({"data": {"status": "failed", "message": "Backend unavailable"}}), None)
    report("ordinary policy statement is preserved", reply_text({"answer": "Damaged items qualify."}), "Damaged items qualify.")


if __name__ == "__main__":
    main()
