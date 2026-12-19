"""World-backed proof for ticket payments."""

import pytest

from test_graded_blockers import TEXT, desk_with, service
from test_pipeline import ASK, PAY, finds
from test_review_880612e import refused


@pytest.mark.parametrize("kind", ["loan", "order", "subscription"])
@pytest.mark.parametrize(("scenario", "owner", "allowed"), [
    ("misread", "sender@example.test", False),
    ("quoted foreign", "other@example.test", False),
    ("missing owner", None, False),
    ("matching owner", "sender@example.test", True),
])
def test_ticket_payment_requires_verified_ownership(tmp_path, kind, scenario, owner, allowed):
    field = f"{kind}_id"
    desk = desk_with(tmp_path, pay=service(**{field: TEXT}))
    desk.event("rq", "ticket.created", ticket_id="T-1")
    text = "Please refund A-100." if scenario != "misread" else "Please refund A-101."
    finds(desk.store, "rq", ticket_id="T-1", text=text, ticket={"from": "sender@example.test"})
    desk.store.put_state("p", "_read/rq/reading", {"text": text, "found": {field: "A-100"}}, "harness")
    record = {field: "A-100"}
    if owner:
        record["customer_email"] = owner
    finds(desk.store, "rq", **record)
    if allowed:
        desk.act(PAY, "refund", "rq", amount=5, **{field: "A-100"})
        assert len(desk.services.done) == 1
    else:
        refused(lambda: desk.act(PAY, "refund", "rq", amount=5, **{field: "A-100"}), "approval_unclear")
        refused(lambda: desk.act(ASK, "approval", "rq", channel="c", subject="Refund", amount=18000, approves={
            "tool": PAY, "once": "large-refund", "arguments": {field: "A-100", "amount": 18000},
        }), "approval_unclear")
        assert desk.services.done == []


def test_an_order_named_in_the_event_does_not_bypass_ownership(tmp_path):
    desk = desk_with(tmp_path, pay=service(order_id=TEXT))
    desk.event("rq", "ticket.created", ticket_id="T-1", order_id="A-100")
    finds(desk.store, "rq", ticket_id="T-1", text="Please refund this order.",
          ticket={"from": "sender@example.test"})
    finds(desk.store, "rq", order_id="A-100", customer_email="other@example.test")
    refused(lambda: desk.act(PAY, "refund", "rq", amount=5, order_id="A-100"), "approval_unclear")
    assert desk.services.done == []


def test_a_matching_account_id_allows_the_approved_payment(tmp_path):
    desk = desk_with(tmp_path, pay=service(order_id=TEXT))
    desk.event("rq", "ticket.created", ticket_id="T-1", order_id="A-100")
    finds(desk.store, "rq", ticket_id="T-1", text="Please refund this order.",
          ticket={"account_id": "C-1"})
    finds(desk.store, "rq", order_id="A-100", account_id="C-1")
    desk.act(ASK, "approval", "rq", channel="c", subject="Refund", amount=18000, approves={
        "tool": PAY, "once": "refund", "arguments": {"order_id": "A-100", "amount": 18000},
    })
    decision = desk.decide("ap-1", 18000)
    desk.act(PAY, "refund", decision, "ap-1", amount=18000, order_id="A-100")
    assert desk.paid == [18000]


def test_a_ticket_payment_without_a_business_target_is_refused(tmp_path):
    desk = desk_with(tmp_path, pay=service())
    desk.event("rq", "ticket.created", ticket_id="T-1")
    refused(lambda: desk.act(PAY, "refund", "rq", amount=5), "approval_unclear")
    assert desk.services.done == []


def test_the_message_body_may_contain_only_the_number(tmp_path):
    desk = desk_with(tmp_path, pay=service(order_id=TEXT))
    desk.event("rq", "ticket.created", ticket_id="T-1")
    finds(desk.store, "rq", ticket_id="T-1", text="A-100", ticket={"from": "sender@example.test"})
    desk.store.put_state("p", "_read/rq/reading", {"text": "A-100", "found": {"order_id": "A-100"}}, "harness")
    finds(desk.store, "rq", order_id="A-100", customer_email="sender@example.test")
    desk.act(PAY, "refund", "rq", amount=5, order_id="A-100")
    assert desk.paid == [5]
