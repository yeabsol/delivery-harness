"""The defects that Codex's review of 89749a2 found, and what is next to them."""

import asyncio
from copy import deepcopy

import pytest
from test_pipeline import ASK, PAY
from test_review_5f1d853 import CORRECTED
from test_review_880612e import HIGHER, LIMIT, Desk, refused
from test_shared_improvements import L

from harness.checks import check_checks, when_due
from harness.consent import note_terms, shown
from harness.payments import proof


def request(desk, rq, once="ask", subject="Refund, please", amount=18000, pay="pay", **arguments):
    return desk.act(ASK, once, rq, channel="c", amount=amount, subject=subject, approves={"tool": PAY, "once": pay, "arguments": arguments | {"amount": amount}})


# --- what the person reads -----------------------------------------------------------------------------------------------------
def test_the_person_first_reads_what_the_approval_releases(tmp_path):
    desk = Desk(tmp_path)
    desk.event("rq", message_id="A", loan_id="L-A")
    request(desk, "rq", subject="A replacement, no refund", loan_id="L-A")
    sent = next(a for t, a, _ in desk.services.done if t == ASK)["subject"]
    assert sent == f"To approve: {PAY}(loan_id=L-A, amount=18000) in USD for message_id A, loan_id L-A. Note: A replacement, no refund"
    assert sent in desk.store.approval("p", "ap-1")["request_json"]  # our record holds what was really shown


def test_the_statement_fits_the_services_own_limits():
    record = {"action": {"tool": "pay", "arguments": {"id": "x", "amount": 5, "note": "private words"}}, "case": [], "currency": None}
    schema = {"input_schema": {"properties": {"reason": {"type": "string", "enum": ["a", "b"]}, "text": {"type": "string", "maxLength": 20}}}}
    assert shown({"reason": "a", "text": "hello"}, record, schema) == {"reason": "a", "text": "To approve: pay(id=x"}
    assert shown({"reason": "a"}, record, schema)["text"].startswith("To approve")  # an app that says nothing cannot hide the action
    assert shown({"amount": 5}, record, {"input_schema": {"properties": {"amount": {}}}}) == {"amount": 5}
    assert shown({"text": "hello"}, None, schema) == {"text": "hello"}


# --- the case and the records ---------------------------------------------------------------------------------------------------
def test_the_event_of_one_loan_cannot_ask_for_the_payment_of_another(tmp_path):
    desk = Desk(tmp_path)
    desk.event("rq", message_id="A", loan_id="L-A")
    assert "this event is about loan L-A" in refused(lambda: request(desk, "rq", loan_id="L-B"), "approval_unclear")
    assert desk.services.done == []
    desk.event("rq-2", message_id="B")  # the event names no loan, so the app finds it out
    request(desk, "rq-2", once="ask-2", loan_id="L-B")


@pytest.mark.parametrize("name,before,after,ok", [
    ("loan_id", "LOAN ALPHA", "LOAN BRAVO", False), ("payee", "Ana Bell", "Bo Cole", False), ("recipient", "Ana Bell", "Bo Cole", False),
    ("reason", "late by one day", "returned late", True), ("reason", "late", "damaged", False)])
def test_only_the_wording_of_an_explanation_may_change(tmp_path, name, before, after, ok):
    desk = Desk(tmp_path)
    tools = asyncio.run(desk.services.schemas())
    changed = deepcopy(tools)
    changed[PAY]["input_schema"]["properties"][name] = {"type": "string"}

    async def schemas():
        return changed
    desk.services.schemas = schemas
    desk.event("rq", message_id="A")
    base = {"loan_id": "L-A"}
    request(desk, "rq", **(base | {name: before}))
    decided = desk.decide("ap-1", 18000)

    def pay():
        desk.act(PAY, "pay", decided, "ap-1", **(base | {name: after, "amount": 18000}))
    if ok:
        pay()
    else:
        assert f"another {name}" in refused(pay)


# --- the policy under which a case was opened -----------------------------------------------------------------------------------
def switched(tmp_path, known):
    old = Desk(tmp_path)
    if known:
        note_terms(old.instance)  # what AppHost does when a version starts
    old.event("rq", message_id="A")
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services)
    new.event("rq-2", message_id="A")
    return new


@pytest.mark.parametrize("known", [True, False])
def test_the_first_payment_after_a_switch_still_has_the_old_limit(tmp_path, known):
    new = switched(tmp_path, known)
    refused(lambda: new.pay("A", 18000, "rq-2"))
    new.event("rq-3", message_id="B")
    new.pay("B", 18000, "rq-3")  # a new case has the new limit


def test_with_unknown_old_terms_even_a_small_payment_waits_but_can_be_approved(tmp_path):
    new = switched(tmp_path, known=False)
    refused(lambda: new.pay("A", 5, "rq-2"))
    new.act(ASK, "ask", "rq-2", channel="c", subject="s", amount=5, approves={"tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L-A", "amount": 5}})
    new.pay("A", 5, new.decide("ap-1", 5), "ap-1")
    assert new.paid == [5]


def test_with_unknown_old_terms_a_service_without_a_guard_waits_too(tmp_path):
    old = Desk(tmp_path)
    old.event("rq", message_id="A")
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services)
    new.instance.guards.clear()
    assert "nobody knows the terms of version 1" in refused(lambda: new.pay("A", 5, "rq"))


def test_a_version_writes_its_terms_down_when_it_starts(tmp_path):
    desk = Desk(tmp_path)
    note_terms(desk.instance)
    assert desk.store.get_state("p", "_terms/1")[0]["limit"] == LIMIT.limit


# --- amounts in an answer --------------------------------------------------------------------------------------------------------
SENT = {"order_id": "o", "amount": 1200, "currency": "USD"}


@pytest.mark.parametrize("answer,expected", [
    ({"refund_amount": 1300, "refund": {"id": "r", "status": "settled"}}, "unclear"),
    ({"refund_amount": 1300, "refund": {"id": "r", "status": "settled", "amount": 1200}}, "unclear"),
    ({"amount": 1300, "refund": {"id": "r", "status": "settled", "amount": 1200}}, "unclear"),
    ({"data": {"amount": 1300, "refund": {"id": "r", "status": "settled"}}}, "unclear"),
    ({"refund_id": "r", "status": "settled", "refund_amount": 1200, "amount": 1300}, "unclear"),
    ({"refund_id": "r", "status": "settled", "refund_amount": "1300"}, "unclear"),
    ({"refund": {"id": "r", "status": "settled", "amount": 1200}, "ledger": [{"refund_amount": 1300}]}, "unclear"),
    ({"refund": {"id": "r", "status": "settled", "amount": 12.5, "amount_cents": 1200}}, "unclear"),
    ({"refund_amount": 1200, "refund": {"id": "r", "status": "settled", "amount": 1200}}, "done"),
    ({"refund": {"id": "r", "status": "settled"}, "order": {"order_id": "o", "amount": 5000, "total": 5000}}, "done"),
    ({"refund": {"id": "r", "status": "settled", "amount": 1200}, "order_total": 5000, "tax_amount": 90}, "done")])
def test_every_amount_for_this_payment_must_agree(answer, expected):
    assert proof(answer, SENT, "payments_refund") == expected


def test_the_same_amount_in_the_other_unit_agrees_only_next_to_the_exact_one():
    def told(**amounts):
        return proof({"refund": {"id": "r", "status": "settled", **amounts}}, {"order_id": "o", "amount_cents": 1200}, "payments_refund")
    assert told(amount=12.0, amount_cents=1200) == "done" and told(amount=12.5, amount_cents=1200) == told(amount=12.0) == "unclear"


# --- the event at which an approval is requested -------------------------------------------------------------------------------
def due(rule, event=None, quoted=True):
    mold = deepcopy(L["mold"])
    mold["events"].append({"kind": "document.received"})
    mold["rules"][6]["text"] = rule
    check = deepcopy(CORRECTED)
    check["deliveries"][1]["kind"] = "document.received"
    call = check["expect"]["calls"][0]
    call.pop("demanded_by", None)
    call |= ({"demanded_by": rule} if quoted else {}) | ({"event": event} if event else {})
    found = check_checks({"checks": [check]}, rule_ids={r["id"] for r in mold["rules"]}, about="R9", mold=mold, tools=L["tools"], samples=L["samples"])[0]
    return when_due(found, mold)[0]


WAIT = "If a case is missing its evidence, wait for the document.received event, and only then ask for approval."


@pytest.mark.parametrize("event", [None, 2])
def test_the_rule_names_the_event_of_the_approval_request(event):
    assert due(WAIT, event) == (1, 1)


def test_a_rule_that_leaves_the_event_open_asks_for_it():
    rule = "Never ask for approval on the document.received event. Keep the case open while it is missing."
    with pytest.raises(ValueError, match='say in "event"'):
        due(rule)
    assert due(rule, event=1) == (0, 0)
