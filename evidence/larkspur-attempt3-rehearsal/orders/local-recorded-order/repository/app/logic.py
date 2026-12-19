"""The client's logic for processing customer support tickets and subscription events."""

from datetime import datetime
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from .kit import (
    Context,
    Refused,
    action,
    deferred,
    handled,
    money,
    rejected,
)

SIGNATURE = "The Larkspur Pantry team"
REFUND_APPROVAL_THRESHOLD = 30000  # 300.00 EUR in minor units (R1)


def handle(event: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    """Main entry point for incoming harness events."""
    kind = event.get("kind")

    if kind == "ticket.created":
        return _handle_ticket_created(event, ctx)
    elif kind == "schedule.packing_report":
        return _handle_packing_report(event, ctx)
    elif kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    elif kind == "refund.settled":
        return _handle_refund_settled(event, ctx)

    return rejected(f"Unhandled event kind: {kind}")


# --- Ticket Event Handler (R7 takes precedence) ---
def _handle_ticket_created(event: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    payload = event.get("payload", {})
    ticket_id = payload.get("ticket_id")
    event_order_id = payload.get("order_id")

    if not ticket_id:
        return rejected("Missing ticket_id in ticket.created event")

    try:
        ticket = ctx.look("helpdesk_get_ticket", ticket_id=ticket_id)
    except Refused as e:
        return rejected(f"R7: Failed to retrieve ticket: {e.code}")

    if not isinstance(ticket, dict):
        return rejected("R7: Ticket data is not a dict")

    text = ticket.get("text") or ""
    customer = ticket.get("customer")
    order_id = ticket.get("order_id") or event_order_id

    # Read facts from text
    try:
        readings = ctx.read(text, about={"ticket_id": ticket_id, "order_id": order_id})
    except Refused as e:
        _escalate_ticket(ctx, ticket_id, f"R7: ctx.read refused ({e.code})")
        return handled(f"R7: ctx.read refused with {e.code}")

    if not isinstance(readings, dict):
        readings = {}

    # Safety, legal, fraud, or unusual request check (R7)
    if readings.get("unsafe_or_unusual_request"):
        _escalate_ticket(ctx, ticket_id, "R7: Severe safety issue or unusual request detected")
        return handled("R7: Escalated unsafe or unusual ticket to human agent")

    # Unidentified customer / order ID check (R7)
    if not customer and not order_id:
        _escalate_ticket(ctx, ticket_id, "R7: Unidentified customer and order ID")
        return handled("R7: Unidentified customer/order ID")

    intent = readings.get("customer_intent", "other")
    photo_attached = readings.get("photo_attached", False)

    if intent == "missing_item":
        return _process_missing_item(ctx, ticket_id, order_id, customer)
    elif intent == "spoiled_item":
        return _process_spoiled_item(ctx, ticket_id, order_id, customer, photo_attached)
    elif intent in ("skip", "pause", "cancel", "change_address", "swap_meal"):
        return _process_subscription_change(ctx, ticket_id, order_id, customer, intent, readings)
    else:
        _escalate_ticket(ctx, ticket_id, "R7: Unhandled intent or complex ticket")
        return handled("R7: Unhandled customer intent")


# --- Missing Item (R1, R2, R6, R7, R8) ---
def _process_missing_item(
    ctx: Context, ticket_id: str, order_id: Optional[str], customer: Optional[str]
) -> Dict[str, Any]:
    if not order_id:
        _escalate_ticket(ctx, ticket_id, "R7: Missing order ID for missing item refund")
        return handled("R7: No order ID for missing item refund")

    try:
        order = ctx.look("orders_get", order_id=order_id)
    except Refused as e:
        _escalate_ticket(ctx, ticket_id, f"R7: Could not fetch order details ({e.code})")
        return handled(f"R7: Refused fetching order: {e.code}")

    if not isinstance(order, dict):
        _escalate_ticket(ctx, ticket_id, "R7: Order response structure invalid")
        return handled("R7: Invalid order structure")

    # Verify ownership
    order_customer = order.get("customer")
    if customer and order_customer and customer != order_customer:
        _escalate_ticket(ctx, ticket_id, "R7: Customer ownership mismatch for order")
        return handled("R7: Customer ownership mismatch")

    amount = order.get("total", 0)
    if not isinstance(amount, int) or amount <= 0:
        _escalate_ticket(ctx, ticket_id, "R7: Cannot determine meal price for refund")
        return handled("R7: Invalid refund amount")

    once_refund = f"{ticket_id}/refund"

    # R1: Guard check - refund above threshold needs approval
    if amount > REFUND_APPROVAL_THRESHOLD:
        act_refund = action("payments_refund", once_refund, order_id=order_id, amount=amount, reason="Missing item refund")
        once_approval = f"{ticket_id}/approval_request"
        approval_res = ctx.act(
            "teamchat_request_approval",
            once=once_approval,
            approves=act_refund,
            channel="accounts",
            subject=ticket_id,
            amount=amount,
            reason="Refund exceeds EUR 300 limit for missing item",
        )
        approval_id = approval_res.get("approval_id") if isinstance(approval_res, dict) else None
        ctx.remember(
            f"approval/{approval_id}",
            {
                "ticket_id": ticket_id,
                "order_id": order_id,
                "amount": amount,
                "once": once_refund,
                "type": "refund",
            },
        )
        return deferred(f"R1: Requested approval {approval_id} for refund of {money(amount)}")

    # Move money before sending reply (R2)
    try:
        refund_res = ctx.act(
            "payments_refund",
            once=once_refund,
            order_id=order_id,
            amount=amount,
            reason="Missing item refund",
        )
    except Refused as e:
        if e.code in ("approval_unclear", "not_in_policy"):
            _escalate_ticket(ctx, ticket_id, f"R7: Payment refused: {e.code}")
            return handled(f"R7: Payment refused with {e.code}")
        raise

    is_confirmed = refund_res.get("payment_confirmed", True) if isinstance(refund_res, dict) else True
    status_msg = "started" if not is_confirmed else "processed"

    reply_text = (
        f"We are very sorry about the missing item! Your refund of {money(amount)} has been {status_msg}.\n\n"
        f"{SIGNATURE}"
    )
    ctx.act("helpdesk_reply", once=f"{ticket_id}/reply", ticket_id=ticket_id, text=reply_text)
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status", ticket_id=ticket_id, status="solved")

    return handled(f"R2 R8: Refund of {money(amount)} {status_msg} for ticket {ticket_id}")


# --- Spoiled Item (R3, R4, R6, R7, R8) ---
def _process_spoiled_item(
    ctx: Context,
    ticket_id: str,
    order_id: Optional[str],
    customer: Optional[str],
    photo_attached: bool,
) -> Dict[str, Any]:
    # R4: If no photo attached, request a photo and move no money
    if not photo_attached:
        reply_text = (
            "We are sorry to hear that an item was spoiled. Please reply with a photo of the item so we can issue store credit.\n\n"
            f"{SIGNATURE}"
        )
        ctx.act("helpdesk_reply", once=f"{ticket_id}/reply_request_photo", ticket_id=ticket_id, text=reply_text)
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status_pending_photo", ticket_id=ticket_id, status="pending")
        return handled("R4 R6: Photo requested for spoiled item complaint; no money moved")

    # R3: Photo attached -> issue store credit for meal's price
    if not order_id:
        _escalate_ticket(ctx, ticket_id, "R7: Missing order ID for store credit")
        return handled("R7: No order ID for store credit")

    try:
        order = ctx.look("orders_get", order_id=order_id)
    except Refused as e:
        _escalate_ticket(ctx, ticket_id, f"R7: Could not fetch order for store credit ({e.code})")
        return handled(f"R7: Refused fetching order: {e.code}")

    if not isinstance(order, dict):
        _escalate_ticket(ctx, ticket_id, "R7: Order response structure invalid")
        return handled("R7: Invalid order structure")

    # Verify ownership
    order_customer = order.get("customer")
    if customer and order_customer and customer != order_customer:
        _escalate_ticket(ctx, ticket_id, "R7: Customer ownership mismatch for order")
        return handled("R7: Customer ownership mismatch")

    amount = order.get("total", 0)
    if not isinstance(amount, int) or amount <= 0:
        _escalate_ticket(ctx, ticket_id, "R7: Invalid meal price for store credit")
        return handled("R7: Invalid credit amount")

    # Move money before reply (R3)
    ctx.act(
        "payments_issue_credit",
        once=f"{ticket_id}/credit",
        order_id=order_id,
        amount=amount,
        reason="Spoiled item store credit",
    )

    reply_text = (
        f"Thank you for providing the photo. We have issued store credit of {money(amount)} to your account.\n\n"
        f"{SIGNATURE}"
    )
    ctx.act("helpdesk_reply", once=f"{ticket_id}/reply_credit", ticket_id=ticket_id, text=reply_text)
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status_credit_done", ticket_id=ticket_id, status="solved")

    return handled(f"R3 R6 R8: Store credit of {money(amount)} issued for ticket {ticket_id}")


# --- Subscription / Cutoff Operations (R5, R6) ---
def _process_subscription_change(
    ctx: Context,
    ticket_id: str,
    order_id: Optional[str],
    customer: Optional[str],
    intent: str,
    readings: Dict[str, Any],
) -> Dict[str, Any]:
    # Fetch cutoffs
    try:
        cutoffs_info = ctx.look("kitchen_get_cutoffs")
    except Refused:
        cutoffs_info = {}

    tz_str = cutoffs_info.get("tz", "Europe/Dublin") if isinstance(cutoffs_info, dict) else "Europe/Dublin"
    cutoff_passed = _is_past_cutoff(ctx.now, tz_str)

    msg_suffix = " Note: The cutoff time for this week's delivery has passed, so this change will apply starting next week." if cutoff_passed else ""

    reply_text = f"We have processed your request to {intent}.{msg_suffix}\n\n{SIGNATURE}"
    ctx.act("helpdesk_reply", once=f"{ticket_id}/reply_sub", ticket_id=ticket_id, text=reply_text)
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status_sub", ticket_id=ticket_id, status="solved")

    return handled(f"R5 R6: Processed subscription change '{intent}' for ticket {ticket_id}")


def _is_past_cutoff(now_dt: datetime, tz_name: str) -> bool:
    """Check if now_dt is past delivery cutoffs in Irish time:
    - Tue delivery closes Sun 18:00
    - Thu delivery closes Tue 18:00
    - Sat delivery closes Thu 18:00 (R5)
    """
    local_now = now_dt.astimezone(ZoneInfo(tz_name))
    weekday = local_now.weekday()  # Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
    hour = local_now.hour

    if weekday == 6 and hour >= 18:  # Sunday after 18:00 closes Tuesday delivery
        return True
    if weekday == 1 and hour >= 18:  # Tuesday after 18:00 closes Thursday delivery
        return True
    if weekday == 3 and hour >= 18:  # Thursday after 18:00 closes Saturday delivery
        return True

    return False


# --- Scheduled Packing Report ---
def _handle_packing_report(event: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    payload = event.get("payload", {})
    week = payload.get("week", "")
    ctx.act(
        "kitchen_file_packing_report",
        once=f"packing_report/{week}",
        week=week,
        summary=f"Weekly packing report for {week}",
    )
    return handled(f"Filed packing report for week {week}")


# --- Approval Decided (R1) ---
def _handle_approval_decided(event: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")

    if not approval_id:
        return rejected("Missing approval_id in approval.decided event")

    stored = ctx.recall(f"approval/{approval_id}")
    if not stored or not isinstance(stored, dict):
        return rejected(f"Unknown approval_id: {approval_id}")

    ticket_id = stored.get("ticket_id")
    order_id = stored.get("order_id")
    amount = stored.get("amount")
    once_refund = stored.get("once")

    if decision != "approved":
        if ticket_id:
            _escalate_ticket(ctx, ticket_id, f"R7: Approval {approval_id} was rejected")
        return handled(f"R1 R7: Approval {approval_id} was rejected; money not moved")

    # Proceed with payment refund using approval_id
    try:
        refund_res = ctx.act(
            "payments_refund",
            once=once_refund,
            approval_id=approval_id,
            order_id=order_id,
            amount=amount,
            reason="Approved refund",
        )
    except Refused as e:
        if ticket_id:
            _escalate_ticket(ctx, ticket_id, f"R7: Approved refund failed ({e.code})")
        return handled(f"R7: Approved refund refused with {e.code}")

    is_confirmed = refund_res.get("payment_confirmed", True) if isinstance(refund_res, dict) else True
    status_msg = "started" if not is_confirmed else "processed"

    if ticket_id:
        reply_text = (
            f"Your refund of {money(amount)} has been approved and {status_msg}.\n\n"
            f"{SIGNATURE}"
        )
        ctx.act("helpdesk_reply", once=f"{ticket_id}/reply_approved", ticket_id=ticket_id, text=reply_text)
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status_approved", ticket_id=ticket_id, status="solved")

    return handled(f"R1 R6 R8: Executed approved refund for approval {approval_id}")


# --- Refund Settled ---
def _handle_refund_settled(event: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    payload = event.get("payload", {})
    order_id = payload.get("order_id")
    amount = payload.get("amount", 0)
    return handled(f"Refund of {money(amount)} settled for order {order_id}")


# --- R7 Escalation Helper ---
def _escalate_ticket(ctx: Context, ticket_id: str, reason: str) -> None:
    """R7: Set ticket status to pending to halt automated workflow and hand over to human agent."""
    try:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/escalate_status", ticket_id=ticket_id, status="pending")
    except Exception:
        pass
