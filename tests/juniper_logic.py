"""Correct logic for the synthetic rehearsal client, so tests need no model. Not part of any product."""

from .kit import Refused, action, days_between, deferred, handled, money, rejected


def handle(event, ctx):
    payload = event["payload"]
    if event["kind"] == "message.created":
        return on_message(payload["message_id"], ctx)
    if event["kind"] == "approval.decided":
        return on_decision(payload, ctx)
    return rejected("unknown kind")


def finish(ctx, message_id, status, text, why):
    if text:
        ctx.act("desk_reply", f"{message_id}/reply/{status}", message_id=message_id, text=f"{text} Juniper Desk")
    ctx.act("desk_set_status", f"{message_id}/status/{status}", message_id=message_id, status=status)
    return handled(why)


def on_message(message_id, ctx):
    message = ctx.look("desk_get_message", message_id=message_id)
    facts = ctx.read(message["text"], about=message["message"])
    if facts["injury"]:
        return finish(ctx, message_id, "with_staff", "", "R5")
    try:
        loan = ctx.look("loans_get", loan_id=facts["loan_id"] or "none")
    except Refused:
        return finish(ctx, message_id, "waiting_on_member", "Which loan number is it?", "R6")
    if loan["damaged"]:
        return finish(ctx, message_id, "with_staff", "", "R3")
    if not loan["returned_on"]:
        return finish(ctx, message_id, "solved", "We refund after the return.", "R1")
    late = max(0, days_between(loan["due_on"], loan["returned_on"]))
    amount = max(0, loan["deposit"] - loan["refunded"] - 500 * late)
    if not amount:
        return finish(ctx, message_id, "solved", "Nothing is left to refund.", "R4")
    case = {"message_id": message_id, "loan_id": loan["loan_id"], "amount": amount}
    if amount > 12000:
        asked = ctx.act("chat_request_approval", f"{message_id}/approval", channel="deposit-approvals",
                        subject=f"Deposit {loan['loan_id']}", amount=amount,
                        approves=action("loans_refund_deposit", f"{message_id}/refund", loan_id=loan["loan_id"], amount=amount))
        ctx.remember(f"approval/{asked['approval_id']}", case)
        return deferred("R2")
    return pay(ctx, case, None)


def pay(ctx, case, approval_id):
    ctx.act("loans_refund_deposit", f"{case['message_id']}/refund", approval_id=approval_id, loan_id=case["loan_id"],
            amount=case["amount"])
    return finish(ctx, case["message_id"], "solved", f"We refunded {money(case['amount'])} (D1).", "R1")


def on_decision(payload, ctx):
    case = ctx.recall(f"approval/{payload['approval_id']}")
    if not case:
        return rejected("unknown approval")
    if payload["decision"] != "approved":
        return finish(ctx, case["message_id"], "with_staff", "", "R2")
    return pay(ctx, case, payload["approval_id"])
