"""Payment authority in the ticket world and the path to a staff handoff."""

import pytest

from test_graded_blockers import TEXT, desk_with, service
from test_pipeline import ASK, PAY, finds
from test_review_880612e import refused


def make_desk(tmp_path):
    desk = desk_with(tmp_path, pay=service(order_id=TEXT))
    desk.instance.ticket_payments_only = True
    return desk


def order_facts(desk, request="rq"):
    finds(desk.store, request, ticket_id="T-1", text="Please refund A-100.",
          ticket={"from": "sender@example.test"})
    finds(desk.store, request, order_id="A-100", customer_email="sender@example.test")


def ask(desk, request):
    return desk.act(ASK, "approval", request, channel="c", subject="Refund", amount=18000, approves={
        "tool": PAY, "once": "refund", "arguments": {"order_id": "A-100", "amount": 18000},
    })


@pytest.mark.parametrize("kind", ["schedule.packing_report", "refund.settled", "message.created", "loan.returned"])
def test_non_ticket_events_cannot_ask_or_move_money_with_an_order_id(tmp_path, kind):
    desk = make_desk(tmp_path)
    desk.event("rq", kind, ticket_id="T-1", order_id="A-100")
    order_facts(desk)
    refused(lambda: desk.act(PAY, "refund", "rq", amount=5, order_id="A-100"), "approval_unclear")
    refused(lambda: ask(desk, "rq"), "approval_unclear")
    assert desk.services.done == []


def test_approval_event_cannot_make_another_payment_under_the_limit(tmp_path):
    desk = make_desk(tmp_path)
    desk.event("rq", "ticket.created", ticket_id="T-1", order_id="A-100")
    order_facts(desk)
    ask(desk, "rq")
    decision = desk.decide("ap-1", 18000)
    refused(lambda: desk.act(PAY, "another-refund", decision, "ap-1", amount=5, order_id="A-100"), "approval_required")
    desk.act(PAY, "refund", decision, "ap-1", amount=18000, order_id="A-100")
    assert desk.paid == [18000]


@pytest.mark.parametrize("owner", [{}, {"customer_email": "other@example.test"}])
def test_order_nested_in_an_owner_envelope_requires_its_own_proof(tmp_path, owner):
    desk = make_desk(tmp_path)
    desk.event("rq", "ticket.created", ticket_id="T-1", order_id="A-100")
    finds(desk.store, "rq", ticket_id="T-1", text="Please refund A-100.",
          ticket={"from": "sender@example.test"})
    finds(desk.store, "rq", customer_email="sender@example.test", order={"id": "A-100", **owner})
    refused(lambda: desk.act(PAY, "refund", "rq", amount=5, order_id="A-100"), "approval_unclear")
    refused(lambda: ask(desk, "rq"), "approval_unclear")
    assert desk.services.done == []


def test_staff_reply_with_refund_description_still_works_after_refusal(tmp_path):
    desk = make_desk(tmp_path)
    fallback = desk.services.schemas

    async def schemas():
        return (await fallback()) | {"helpdesk_reply": {
            "description": "Reply to staff about a request for money back.",
            "input_schema": {"type": "object", "required": ["ticket_id", "text", "idempotency_key"],
                             "properties": dict.fromkeys(("ticket_id", "text", "idempotency_key"), TEXT)},
        }}

    desk.services.schemas = schemas
    desk.event("rq", "ticket.created", ticket_id="T-1", order_id="A-100")
    refused(lambda: desk.act(PAY, "refund", "rq", amount=5, order_id="A-100"), "approval_unclear")
    desk.act("helpdesk_reply", "staff-note", "rq", ticket_id="T-1", text="Payment ownership could not be verified.")
    assert [tool for tool, _, _ in desk.services.done] == ["helpdesk_reply"]
