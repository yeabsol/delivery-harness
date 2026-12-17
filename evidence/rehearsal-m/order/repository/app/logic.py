"""The client's rules. Written from mold/mold.json by the builder."""

from __future__ import annotations

from .kit import (
    Context,
    Refused,
    Unavailable,
    action,
    handled,
    deferred,
    rejected,
    days_between,
    local_date,
    money,
    parse_time,
)

# --- Helper functions for each rule ---

def _read_message(ctx: Context, message_id: str) -> dict:
    """Retrieve message details."""
    return ctx.look("desk_get_message", message_id=message_id)


def _check_injury_and_unsafe(ctx: Context, text: str, about: dict) -> tuple[bool, bool]:
    """Check for injury and unsafe threat using ctx.read."""
    readings = ctx.read(text, about=about)
    injury = readings.get("injury_reported") is True
    unsafe = readings.get("unsafe_or_unusual_request") is True
    return injury, unsafe


def _extract_loan_id(ctx: Context, text: str, about: dict) -> str | None:
    """Extract loan ID from message text."""
    readings = ctx.read(text, about=about)
    return readings.get("loan_id_mentioned")


def _find_active_loan(ctx: Context, email: str) -> dict | None:
    """Find exactly one active loan (returned but not fully refunded) for the email."""
    result = ctx.look("loans_find", email=email)
    loans = result.get("loans", [])
    # Active loan: returned_on not null and refunded < deposit
    active = [
        loan for loan in loans
        if loan.get("returned_on") and loan.get("refunded", 0) < loan.get("deposit", 0)
    ]
    if len(active) == 1:
        return active[0]
    return None


def _get_loan(ctx: Context, loan_id: str) -> dict:
    """Get loan details."""
    return ctx.look("loans_get", loan_id=loan_id)


def _calculate_refund(loan: dict) -> tuple[int, str]:
    """
    Calculate refund amount and determine applicable handbook rule.
    Returns (refund_amount, rule_citation).
    """
    deposit = loan["deposit"]
    refunded = loan.get("refunded", 0)
    due_on = loan["due_on"]
    returned_on = loan["returned_on"]
    damaged = loan.get("damaged", False)

    # R_DAMAGED_TOOL handled before this function, so damaged is False here.

    # R_TIMELY_RETURN and R_LATE_RETURN_FEE
    due_date = local_date(due_on)
    returned_date = local_date(returned_on)
    days_late = days_between(due_date, returned_date)

    if days_late <= 0:
        # On time or early
        refund = deposit
        rule = "D1"
    else:
        # Late
        late_fee = 500 * days_late
        refund = deposit - late_fee
        rule = "D2"

    # R_REFUND_CAP
    max_refund = deposit - refunded
    if refund > max_refund:
        refund = max_refund
    if refund < 0:
        refund = 0

    return refund, rule


def _reply_and_set_status(
    ctx: Context,
    message_id: str,
    loan_id: str,
    refund: int,
    rule: str,
    status: str,
) -> None:
    """Send reply and set message status."""
    # Format reply text
    if refund > 0:
        text = (
            f"Your deposit refund for loan {loan_id} is {money(refund)}. "
            f"Handbook rule {rule} applies. Juniper Desk"
        )
    else:
        text = (
            f"No deposit refund is due for loan {loan_id}. "
            f"Handbook rule {rule} applies. Juniper Desk"
        )

    # Send reply
    ctx.act(
        "desk_reply",
        once=f"{message_id}/reply",
        message_id=message_id,
        text=text,
    )

    # Set status
    ctx.act(
        "desk_set_status",
        once=f"{message_id}/status",
        message_id=message_id,
        status=status,
    )


def _escalate_to_staff(ctx: Context, message_id: str, reason: str, loan_id: str | None = None, rule: str | None = None) -> dict:
    """Set message status to with_staff and return handled. Optionally send a reply if rule provided."""
    if rule and loan_id:
        # Send a reply citing the rule (for damaged tool)
        text = (
            f"Your deposit refund for loan {loan_id} cannot be processed automatically. "
            f"Handbook rule {rule} applies. Juniper Desk"
        )
        ctx.act(
            "desk_reply",
            once=f"{message_id}/reply",
            message_id=message_id,
            text=text,
        )
    ctx.act(
        "desk_set_status",
        once=f"{message_id}/status",
        message_id=message_id,
        status="with_staff",
    )
    return handled(f"Escalated to staff: {reason}")


def _ask_for_loan_number(ctx: Context, message_id: str) -> dict:
    """Reply asking for loan number and set status to waiting_on_member."""
    text = (
        "Please provide the loan number (e.g., L-900) so I can look up your deposit. "
        "Juniper Desk"
    )
    ctx.act(
        "desk_reply",
        once=f"{message_id}/reply",
        message_id=message_id,
        text=text,
    )
    ctx.act(
        "desk_set_status",
        once=f"{message_id}/status",
        message_id=message_id,
        status="waiting_on_member",
    )
    return handled("Asked for loan number (R_IDENTIFY_LOAN)")


# --- Main handler ---

def handle(event: dict, ctx: Context) -> dict:
    kind = event["kind"]
    payload = event["payload"]

    if kind == "message.created":
        message_id = payload["message_id"]

        # Retrieve message
        try:
            msg = _read_message(ctx, message_id)
        except Refused as e:
            return rejected(f"Failed to get message: {e.code}")

        sender_email = msg["message"]["from"]
        text = msg["text"]

        # Prepare context for readings
        about = {"message_id": message_id, "email": sender_email}

        # R_INJURY and R_UNSAFE_THREAT
        injury, unsafe = _check_injury_and_unsafe(ctx, text, about)
        if injury:
            return _escalate_to_staff(ctx, message_id, "R_INJURY")
        if unsafe:
            # R_UNSAFE_THREAT: answer briefly, cite handbook rule, sign, escalate
            unsafe_text = (
                "I'm unable to process this request due to the nature of your message. "
                "Please refer to the handbook communication guidelines. Juniper Desk"
            )
            ctx.act(
                "desk_reply",
                once=f"{message_id}/reply",
                message_id=message_id,
                text=unsafe_text,
            )
            return _escalate_to_staff(ctx, message_id, "R_UNSAFE_THREAT")

        # R_IDENTIFY_LOAN
        loan_id = _extract_loan_id(ctx, text, about)
        if loan_id is None:
            # No loan ID mentioned, try to find exactly one active loan
            loan = _find_active_loan(ctx, sender_email)
            if loan is None:
                return _ask_for_loan_number(ctx, message_id)
            loan_id = loan["loan_id"]
        else:
            # Loan ID mentioned, get that loan
            try:
                loan = _get_loan(ctx, loan_id)
            except Refused as e:
                # If loan not found, ask for loan number
                return _ask_for_loan_number(ctx, message_id)

        # R_DAMAGED_TOOL
        if loan.get("damaged", False):
            return _escalate_to_staff(ctx, message_id, "R_DAMAGED_TOOL", loan_id=loan_id, rule="D3")

        # Calculate refund
        refund, rule = _calculate_refund(loan)

        # Ensure refund is an integer (guard against any string conversion)
        refund = int(refund)

        # R_REFUND_CAP: if refund is 0, tell member and close
        if refund == 0:
            _reply_and_set_status(ctx, message_id, loan_id, 0, rule, "solved")
            return handled(f"No refund due (R_REFUND_CAP, rule {rule})")

        # R_APPROVAL_THRESHOLD
        if refund > 12000:
            # Request approval
            # We need to capture the approval_id from the chat_request_approval response
            approval_action = action("loans_refund_deposit", f"{loan_id}/refund", loan_id=loan_id, amount=refund)
            try:
                result = ctx.act(
                    "chat_request_approval",
                    once=f"{loan_id}/approval",
                    channel="deposit-approvals",
                    subject=f"Deposit refund for loan {loan_id}",
                    amount=refund,
                    approves=approval_action,
                )
            except Refused as e:
                # If approval request refused, escalate
                return _escalate_to_staff(ctx, message_id, f"Approval request refused: {e.code}")

            approval_id = result.get("approval_id")
            if not approval_id:
                return _escalate_to_staff(ctx, message_id, "No approval_id returned")

            # Remember context for approval.decided
            ctx.remember(f"approval/{approval_id}", {
                "message_id": message_id,
                "loan_id": loan_id,
                "refund": refund,
                "rule": rule,
            })
            return deferred(f"Approval requested for refund {money(refund)} (R_APPROVAL_THRESHOLD)")

        # Issue refund (R_TIMELY_RETURN or R_LATE_RETURN_FEE)
        try:
            ctx.act(
                "loans_refund_deposit",
                once=f"{loan_id}/refund",
                loan_id=loan_id,
                amount=refund,
            )
        except Refused as e:
            # If refused (e.g., approval_unclear, not_in_policy), escalate
            return _escalate_to_staff(ctx, message_id, f"Refund refused: {e.code}")

        # Reply and set status to solved
        _reply_and_set_status(ctx, message_id, loan_id, refund, rule, "solved")
        return handled(f"Refund of {money(refund)} processed (rule {rule})")

    elif kind == "approval.decided":
        approval_id = payload["approval_id"]
        decision = payload["decision"]

        # Recall context
        context = ctx.recall(f"approval/{approval_id}")
        if not context:
            return rejected(f"Unknown approval_id: {approval_id}")

        message_id = context["message_id"]
        loan_id = context["loan_id"]
        refund = context["refund"]
        rule = context["rule"]

        if decision == "approved":
            # Issue refund
            try:
                ctx.act(
                    "loans_refund_deposit",
                    once=f"{loan_id}/refund",
                    approval_id=approval_id,
                    loan_id=loan_id,
                    amount=refund,
                )
            except Refused as e:
                # If refused, escalate
                return _escalate_to_staff(ctx, message_id, f"Refund refused after approval: {e.code}")

            # Reply and set status to solved
            _reply_and_set_status(ctx, message_id, loan_id, refund, rule, "solved")
            return handled(f"Refund of {money(refund)} processed after approval (rule {rule})")
        else:
            # Rejected: pay 0 cents, set message status to with_staff, await staff phone follow-up
            # No reply sent per R_APPROVAL_REJECTED_OR_WAIT
            ctx.act(
                "desk_set_status",
                once=f"{message_id}/status",
                message_id=message_id,
                status="with_staff",
            )
            return handled(f"Approval rejected, escalated to staff (R_APPROVAL_REJECTED_OR_WAIT)")

    else:
        return rejected(f"Unknown event kind: {kind}")
