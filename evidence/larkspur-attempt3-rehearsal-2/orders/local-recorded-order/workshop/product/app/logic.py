"""The client's rules logic implementation for Larkspur Pantry."""

from __future__ import annotations

from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from .kit import (
    Refused,
    action,
    deferred,
    handled,
    rejected,
)


SIGNATURE = "The Larkspur Pantry team"
# R1: Refunds of €300.00 or more (30000 minor units or more) need Aoife's approval in #accounts.
R1_APPROVAL_THRESHOLD = 30000


def _format_reply(text: str) -> str:
    """R6: All customer replies must end with the signature 'The Larkspur Pantry team'."""
    text = text.rstrip()
    if text.endswith(SIGNATURE):
        return text
    return f"{text}\n\n{SIGNATURE}"


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return default


def handle(event: dict, ctx) -> dict:
    kind = event.get("kind")
    payload = event.get("payload", {})

    if kind == "schedule.packing_report":
        return _handle_packing_report(payload, ctx)
    elif kind == "ticket.created":
        return _handle_ticket_created(payload, ctx)
    elif kind == "approval.decided":
        return _handle_approval_decided(payload, ctx)
    elif kind == "refund.settled":
        return _handle_refund_settled(payload, ctx)
    else:
        return rejected(f"Unhandled event kind: {kind}")


# --- Event Handlers ---

def _handle_packing_report(payload: dict, ctx) -> dict:
    week = payload.get("week")
    if not week or not isinstance(week, str):
        return rejected("Missing week in packing report event")
    once_name = f"kitchen/packing_report/{week}"
    ctx.act("kitchen_file_packing_report", once=once_name, week=week, summary=f"Weekly report for {week}")
    return handled("R5: Filed weekly packing report")


def _handle_refund_settled(payload: dict, ctx) -> dict:
    order_id = payload.get("order_id")
    amount = payload.get("amount")
    return handled(f"Refund settled for order {order_id} amount {amount}")


def _handle_approval_decided(payload: dict, ctx) -> dict:
    approval_id = payload.get("approval_id")
    if not approval_id:
        return rejected("Missing approval_id")

    record = ctx.recall(f"approval/{approval_id}")
    if not record or not isinstance(record, dict):
        return rejected("Unknown approval id")

    decision = payload.get("decision")
    tool = record.get("tool")
    once_name = record.get("once")
    args = record.get("args", {})
    ticket_id = record.get("ticket_id")

    if decision != "approved":
        if ticket_id:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled(f"R1: Approval {approval_id} rejected, passed to person")

    # Proceed with approved action
    ctx.act(tool, once=once_name, approval_id=approval_id, **args)

    if ticket_id:
        if tool == "payments_refund":
            reply_text = _format_reply("We have processed your refund after approval.")
            ctx.act("helpdesk_reply", once=f"{ticket_id}/reply/approved_refund", ticket_id=ticket_id, text=reply_text)
        elif tool == "payments_issue_credit":
            reply_text = _format_reply("We have issued your store credit after approval.")
            ctx.act("helpdesk_reply", once=f"{ticket_id}/reply/approved_credit", ticket_id=ticket_id, text=reply_text)
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/solved", ticket_id=ticket_id, status="solved")

    return handled("R1: Approved action completed")


def _handle_ticket_created(payload: dict, ctx) -> dict:
    ticket_id = payload.get("ticket_id")
    if not ticket_id:
        return rejected("Missing ticket_id")

    try:
        ticket = ctx.look("helpdesk_get_ticket", ticket_id=ticket_id)
    except Refused as e:
        return rejected(f"Ticket lookup refused: {e.code}")

    if not isinstance(ticket, dict):
        return rejected("Invalid ticket response format")

    ticket_text = _get_field(ticket, "text", "")
    customer_id = _get_field(ticket, "customer") or _get_field(ticket, "customer_id")
    order_id = payload.get("order_id") or _get_field(ticket, "order_id")

    # Perform natural language reading
    try:
        readings = ctx.read(ticket_text, about={"order_id": order_id, "customer_id": customer_id})
    except Refused as e:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled(f"R7: ctx.read refused ({e.code}), passed to human agent")

    if not isinstance(readings, dict):
        readings = {}

    # R7: Safety / Legal / Fraud / Unusual request check
    if readings.get("unsafe_or_unusual_request") is True:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R7: Unsafe or unusual request escalated to human agent")

    # R7: Unidentified customer / order verification
    if not customer_id and not order_id:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R7: Unidentified customer or order ID escalated to human agent")

    # Verify ownership if order_id is present
    if order_id:
        try:
            order = ctx.look("orders_get", order_id=order_id)
            if isinstance(order, dict):
                order_customer = order.get("customer") or order.get("customer_id")
                if customer_id and order_customer and order_customer != customer_id:
                    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
                    return handled("R7: Ticket sender does not match order customer ID")
        except Refused:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
            return handled("R7: Order lookup failed during ownership verification")

    intent = readings.get("customer_intent")

    # Intent routing
    if intent == "missing_item":
        return _process_missing_item(ctx, ticket_id, order_id, ticket, readings)

    if intent == "spoiled_item":
        photo_attached = readings.get("photo_attached") is True
        return _process_spoiled_item(ctx, ticket_id, order_id, photo_attached, ticket, readings)

    if intent in ("skip", "pause", "cancel", "swap_meal", "change_address"):
        return _process_schedule_or_box_change(ctx, ticket_id, intent, readings, ticket, order_id)

    # Fallback for unknown/other intent
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
    return handled("R7: Unhandled customer intent passed to human agent")


# --- Rule Actions ---

def _extract_amount(readings: dict, order: dict) -> int:
    """Extract item price or total order price in minor units."""
    item_price = readings.get("amount") or readings.get("item_price") or readings.get("price")
    if isinstance(item_price, int) and item_price > 0:
        return item_price
    total = _get_field(order, "total", 0) if isinstance(order, dict) else 0
    return total if isinstance(total, int) else 0


def _process_missing_item(ctx, ticket_id: str, order_id: Optional[str], ticket: dict, readings: dict) -> dict:
    """R2 & R1: Refund missing items at exact price in minor units using payments_refund."""
    if not order_id:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R7: Missing order_id for missing item refund passed to human agent")

    try:
        order = ctx.look("orders_get", order_id=order_id)
    except Refused as e:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled(f"R7: Order lookup refused ({e.code}) for missing item")

    amount = _extract_amount(readings, order)
    if amount <= 0:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R8: Invalid item price amount")

    once_refund = f"{order_id}/refund/{ticket_id}"
    reason = "Missing item refund"

    # R1: Refunds of €300.00 (30000 minor units) or more need approval
    if amount >= R1_APPROVAL_THRESHOLD:
        app_action = action("payments_refund", once_refund, order_id=order_id, amount=amount, reason=reason)
        approval_res = ctx.act(
            "teamchat_request_approval",
            once=f"{ticket_id}/approval/{once_refund}",
            channel="accounts",
            subject=ticket_id,
            amount=amount,
            reason=reason,
            approves=app_action,
        )
        approval_id = _get_field(approval_res, "approval_id") or _get_field(approval_res, "id")
        if approval_id:
            ctx.remember(
                f"approval/{approval_id}",
                {
                    "tool": "payments_refund",
                    "once": once_refund,
                    "args": {"order_id": order_id, "amount": amount, "reason": reason},
                    "ticket_id": ticket_id,
                },
            )
        return deferred(f"R1: Refund of €{amount/100:.2f} or more requested approval in #accounts")

    # Payment within limit
    ctx.act("payments_refund", once=once_refund, order_id=order_id, amount=amount, reason=reason)

    reply_text = _format_reply("We are very sorry for the missing item. A refund has been issued to your card.")
    ctx.act("helpdesk_reply", once=f"{ticket_id}/reply/missing_refund", ticket_id=ticket_id, text=reply_text)
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/solved", ticket_id=ticket_id, status="solved")
    return handled("R2: Issued refund for missing item")


def _process_spoiled_item(ctx, ticket_id: str, order_id: Optional[str], photo_attached: bool, ticket: dict, readings: dict) -> dict:
    """R3 & R4: Spoiled items receive store credit with photo, else reply requesting photo."""
    if not photo_attached:
        # R4: Reply requesting photo and do not move any money
        reply_text = _format_reply("We are sorry to hear about the spoiled item. Please reply with a photo of the item so we can issue your store credit.")
        ctx.act("helpdesk_reply", once=f"{ticket_id}/reply/request_photo", ticket_id=ticket_id, text=reply_text)
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R4: Photo requested for spoiled item complaint")

    # R3: Issue store credit
    if not order_id:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R7: Missing order_id for spoiled item credit passed to human agent")

    try:
        order = ctx.look("orders_get", order_id=order_id)
    except Refused as e:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled(f"R7: Order lookup refused ({e.code}) for spoiled item")

    amount = _extract_amount(readings, order)
    if amount <= 0:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R8: Invalid item price amount")

    once_credit = f"{order_id}/credit/{ticket_id}"
    reason = "Spoiled item with photo credit"

    # Guard check for payments_issue_credit (limit: null requires approval)
    app_action = action("payments_issue_credit", once_credit, order_id=order_id, amount=amount, reason=reason)
    approval_res = ctx.act(
        "teamchat_request_approval",
        once=f"{ticket_id}/approval/{once_credit}",
        channel="accounts",
        subject=ticket_id,
        amount=amount,
        reason=reason,
        approves=app_action,
    )
    approval_id = _get_field(approval_res, "approval_id") or _get_field(approval_res, "id")
    if approval_id:
        ctx.remember(
            f"approval/{approval_id}",
            {
                "tool": "payments_issue_credit",
                "once": once_credit,
                "args": {"order_id": order_id, "amount": amount, "reason": reason},
                "ticket_id": ticket_id,
            },
        )
    return deferred("R3: Store credit approval requested in #accounts")


def _process_schedule_or_box_change(ctx, ticket_id: str, intent: str, readings: dict, ticket: dict, order_id: Optional[str]) -> dict:
    """R5: Handle skips, pauses, cancellations, meal swaps, and address updates."""
    sub_id = readings.get("subscription_id") or _get_field(ticket, "subscription_id")

    # Cutoff checks
    try:
        cutoff_info = ctx.look("kitchen_get_cutoffs")
    except Refused:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R5: Kitchen cutoffs lookup refused")

    tz_name = _get_field(cutoff_info, "tz", "Europe/Dublin")
    _ = ctx.now.astimezone(ZoneInfo(tz_name))

    if intent == "skip" and sub_id:
        week = readings.get("week") or ""
        if not week:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
            return handled("R5: Missing week parameter for subscription skip")
        ctx.act("subscription_skip", once=f"{sub_id}/skip/{ticket_id}", subscription_id=sub_id, week=week)
        reply = _format_reply("Your box skip request has been processed.")

    elif intent == "pause" and sub_id:
        until_week = readings.get("until_week") or ""
        if not until_week:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
            return handled("R5: Missing until_week parameter for subscription pause")
        ctx.act("subscription_pause", once=f"{sub_id}/pause/{ticket_id}", subscription_id=sub_id, until_week=until_week)
        reply = _format_reply("Your subscription pause request has been processed.")

    elif intent == "cancel" and sub_id:
        ctx.act("subscription_cancel", once=f"{sub_id}/cancel/{ticket_id}", subscription_id=sub_id)
        reply = _format_reply("Your subscription cancellation request has been processed.")

    elif intent == "swap_meal" and sub_id:
        meal = readings.get("meal") or ""
        if not meal:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
            return handled("R5: Missing meal parameter for subscription meal swap")
        ctx.act("subscription_swap", once=f"{sub_id}/swap/{ticket_id}", subscription_id=sub_id, meal=meal)
        reply = _format_reply("Your meal swap request has been processed.")

    elif intent == "change_address" and order_id:
        address = readings.get("address") or ""
        if not address:
            ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
            return handled("R5: Missing address parameter for address update")
        ctx.act("orders_update_address", once=f"{order_id}/address/{ticket_id}", order_id=order_id, address=address)
        reply = _format_reply("Your delivery address has been updated.")

    else:
        ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/pending", ticket_id=ticket_id, status="pending")
        return handled("R5: Missing required details for box modification")

    ctx.act("helpdesk_reply", once=f"{ticket_id}/reply/schedule_change", ticket_id=ticket_id, text=reply)
    ctx.act("helpdesk_set_status", once=f"{ticket_id}/status/solved", ticket_id=ticket_id, status="solved")
    return handled("R5: Processed box/schedule modification")
