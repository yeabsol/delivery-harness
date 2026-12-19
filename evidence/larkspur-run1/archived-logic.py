"""The client's rules. Written from mold/mold.json by the builder."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .kit import (
    Refused,
    Unavailable,
    action,
    days_between,
    deferred,
    handled,
    local_date,
    rejected,
)


def _sign_reply(message: str) -> str:
    """R1: All reply messages to customers must be signed 'The Larkspur Pantry team'."""
    clean_msg = message.strip()
    return f"{clean_msg}\n\nThe Larkspur Pantry team"


def _pass_to_person(ctx, ticket_id: str | None, rule_id: str, reason: str, post_alert: bool = False):
    """Hand over a case to a human agent for safety/legal issues (R6). Sets status to open and posts alert."""
    if ticket_id:
        try:
            ctx.act(
                "helpdesk_set_status",
                once=f"{ticket_id}/status/open",
                ticket_id=ticket_id,
                status="open",
            )
        except Exception:
            pass
        if post_alert:
            try:
                ctx.act(
                    "teamchat_post",
                    once=f"{ticket_id}/alert/customer-care",
                    channel="#customer-care",
                    text=f"⚠️ Safety/Legal escalation for ticket {ticket_id}: {reason}",
                )
            except Exception:
                pass
    return handled(f"Passed to person ({rule_id}: {reason})")


def _handover_to_person(ctx, ticket_id: str, rule_id: str, reason: str, reply_text: str):
    """Hand over a case to a human agent for non-safety issues. Sends a signed reply and sets status to pending."""
    ctx.act(
        "helpdesk_reply",
        once=f"{ticket_id}/reply/handover",
        ticket_id=ticket_id,
        text=_sign_reply(reply_text),
    )
    ctx.act(
        "helpdesk_set_status",
        once=f"{ticket_id}/status/pending",
        ticket_id=ticket_id,
        status="pending",
    )
    return handled(f"Handover to person ({rule_id}: {reason})")


def _get_ticket(ctx, ticket_id: str):
    try:
        data = ctx.look("helpdesk_get_ticket", ticket_id=ticket_id)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _get_order(ctx, order_id: str):
    try:
        data = ctx.look("orders_get", order_id=order_id)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _parse_cutoff_datetime(cutoff_str: str, target_date) -> datetime | None:
    # Cutoff strings like "sun 18:00", "tue 18:00", "thu 18:00"
    try:
        parts = cutoff_str.split()
        if len(parts) == 2:
            time_parts = parts[1].split(":")
            hour = int(time_parts[0])
            minute = int(time_parts[1])
            return datetime(
                target_date.year,
                target_date.month,
                target_date.day,
                hour,
                minute,
                tzinfo=ZoneInfo("Europe/Dublin"),
            )
    except Exception:
        pass
    return None


def _request_approval(ctx, ticket_id: str, order_id: str, amount: int, reason: str, tool: str, once: str, arguments: dict):
    """Request approval for a payment/credit action. Returns approval_id or raises."""
    # The approval request goes to #accounts per R4
    approval_res = ctx.act(
        "teamchat_request_approval",
        once=f"{ticket_id}/approval_request/{once}",
        channel="#accounts",
        subject=ticket_id,
        amount=amount,
        reason=reason,
        approves=action(tool, once, **arguments),
    )
    if not isinstance(approval_res, dict) or "approval_id" not in approval_res:
        raise Refused("approval_failed", "Approval request did not return an approval_id")
    approval_id = approval_res["approval_id"]
    # Remember everything needed to complete the action after approval
    ctx.remember(
        f"approval/{approval_id}",
        {
            "ticket_id": ticket_id,
            "order_id": order_id,
            "amount": amount,
            "reason": reason,
            "tool": tool,
            "once": once,
            "arguments": arguments,
        },
    )
    return approval_id


def handle_ticket_created(event: dict, ctx):
    payload = event.get("payload") or {}
    ticket_id = payload.get("ticket_id")
    order_id = payload.get("order_id")

    if not ticket_id:
        return rejected("Missing ticket_id in payload")

    ticket = _get_ticket(ctx, ticket_id)
    if not ticket:
        # R7: Unidentifiable ticket / customer
        return _handover_to_person(ctx, ticket_id, "R7", "Ticket not found or structure unknown",
                                   "We're unable to locate your ticket. Could you please provide your order ID or account details so we can help you?")

    # Extract text safely
    text = ticket.get("text")
    if not isinstance(text, str):
        text = ""

    # Check order_id from payload or ticket
    if not order_id:
        order_id = ticket.get("order_id")

    customer_id = ticket.get("customer") or ticket.get("customer_id")

    # R7: If ticket cannot be matched to customer or order ID
    if not order_id and not customer_id:
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/clarification",
            ticket_id=ticket_id,
            text=_sign_reply(
                "Could you please provide your order ID or account details so we can help you?"
            ),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/pending",
            ticket_id=ticket_id,
            status="pending",
        )
        return handled("R7: Requested clarification for unidentifiable ticket")

    order = _get_order(ctx, order_id) if order_id else None

    # If order_id provided but order not found, treat as unidentifiable (R7)
    if order_id and not order:
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/clarification",
            ticket_id=ticket_id,
            text=_sign_reply(
                "We couldn't find an order with that ID. Could you please double-check your order ID or provide your account details?"
            ),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/pending",
            ticket_id=ticket_id,
            status="pending",
        )
        return handled("R7: Requested clarification for invalid order ID")

    # Read facts from text
    try:
        readings = ctx.read(text, about={"order": order, "ticket": ticket})
    except Refused as e:
        return _handover_to_person(ctx, ticket_id, "R7", f"ctx.read refused: {e.code}",
                                   "We're having trouble understanding your request. A team member will review it shortly.")
    except Exception as e:
        return _handover_to_person(ctx, ticket_id, "R7", f"ctx.read error: {e}",
                                   "We're having trouble understanding your request. A team member will review it shortly.")

    if not isinstance(readings, dict):
        readings = {}

    # R6: Safety / legal issue
    if readings.get("unsafe_or_unusual") or readings.get("customer_intent") == "safety_or_legal":
        return _pass_to_person(ctx, ticket_id, "R6", "Severe safety or legal issue detected", post_alert=True)

    intent = readings.get("customer_intent")

    # R3: Spoiled item
    if intent == "spoiled_item":
        return _handle_spoiled_item(ctx, ticket_id, order_id, order, readings)

    # R5: Box changes
    if intent in ("skip", "pause", "cancel", "change_address", "swap_meal"):
        return _handle_box_changes(ctx, ticket_id, order_id, order, ticket, intent, readings)

    # R2, R8: Missing item refund
    if intent == "missing_item":
        return _handle_missing_item(ctx, ticket_id, order_id, order)

    # Default fallback for other intents
    # For unhandled intents, reply generically and set status to solved (no handover)
    ctx.act(
        "helpdesk_reply",
        once=f"{ticket_id}/reply/generic",
        ticket_id=ticket_id,
        text=_sign_reply("Thank you for your message. We've received it and will get back to you if needed."),
    )
    ctx.act(
        "helpdesk_set_status",
        once=f"{ticket_id}/status/solved",
        ticket_id=ticket_id,
        status="solved",
    )
    return handled("Generic reply for unhandled intent")


def _handle_spoiled_item(ctx, ticket_id: str, order_id: str | None, order: dict | None, readings: dict):
    """R3: Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money."""
    if not order_id or not order:
        return _handover_to_person(ctx, ticket_id, "R3", "Missing order for spoiled item request",
                                   "We need your order details to process this. A team member will follow up.")

    photo_provided = readings.get("photo_provided")
    if not photo_provided:
        # Ask for photo
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/ask_photo",
            ticket_id=ticket_id,
            text=_sign_reply(
                "We're sorry to hear about the spoiled item. To issue store credit, we need a photo of the item. Could you please attach one?"
            ),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/pending",
            ticket_id=ticket_id,
            status="pending",
        )
        return handled("R3: Asked for photo for spoiled item")

    # Photo provided: issue store credit for the meal price
    meal_price = order.get("meal_price") or order.get("total")
    if not isinstance(meal_price, int) or meal_price <= 0:
        return _handover_to_person(ctx, ticket_id, "R3", "Could not determine valid meal credit amount",
                                   "We're unable to determine the credit amount. A team member will review.")

    # Issue store credit (no approval threshold for credit per guards)
    try:
        credit_res = ctx.act(
            "payments_issue_credit",
            once=f"{ticket_id}/credit/{order_id}",
            order_id=order_id,
            amount=meal_price,
            reason="Spoiled item credit",
        )
    except Refused as e:
        return _handover_to_person(ctx, ticket_id, "R3", f"Credit refused: {e.code}",
                                   "We encountered an issue issuing credit. A team member will review.")

    ctx.act(
        "helpdesk_reply",
        once=f"{ticket_id}/reply/credit_issued",
        ticket_id=ticket_id,
        text=_sign_reply("We have issued store credit for the spoiled item."),
    )
    ctx.act(
        "helpdesk_set_status",
        once=f"{ticket_id}/status/solved",
        ticket_id=ticket_id,
        status="solved",
    )
    return handled("R3: Spoiled item credit issued")


def _handle_missing_item(ctx, ticket_id: str, order_id: str | None, order: dict | None):
    """R2, R8: Missing item refund to card within 7 days; R4: Refunds >= €300 need approval."""
    if not order_id or not order:
        return _handover_to_person(ctx, ticket_id, "R2", "Missing order for refund request",
                                   "We need your order details to process this. A team member will follow up.")

    delivered_at = order.get("delivered_at") or order.get("delivery_date")
    if delivered_at:
        days = days_between(delivered_at, ctx.now, zone="Europe/Dublin")
        if days > 7:
            # Outside 7 days window (R8)
            ctx.act(
                "helpdesk_reply",
                once=f"{ticket_id}/reply/outside_7_days",
                ticket_id=ticket_id,
                text=_sign_reply(
                    "We are sorry to hear about your missing item. However, missing or damaged items must be reported within 7 days of delivery."
                ),
            )
            ctx.act(
                "helpdesk_set_status",
                once=f"{ticket_id}/status/solved",
                ticket_id=ticket_id,
                status="solved",
            )
            return handled("R8: Refund request past 7 days limit")

    # Amount to refund (meal price or total if not specified)
    meal_price = order.get("meal_price") or order.get("total")
    if not isinstance(meal_price, int) or meal_price <= 0:
        return _handover_to_person(ctx, ticket_id, "R2", "Could not determine valid meal refund amount",
                                   "We're unable to determine the refund amount. A team member will review.")

    # Guard for payments_refund has limit: null -> always ask for approval first.
    # Since approval_tool is null, we cannot get automated approval, but we can request human approval via teamchat.
    # Request approval for all refunds (per guard).
    once_name = f"{ticket_id}/refund/{order_id}"
    arguments = {"order_id": order_id, "amount": meal_price, "reason": "Missing item refund"}
    try:
        approval_id = _request_approval(
            ctx, ticket_id, order_id, meal_price, "Missing item refund", "payments_refund", once_name, arguments
        )
    except Refused as e:
        return _handover_to_person(ctx, ticket_id, "R4", f"Approval request failed: {e.code}",
                                   "We're unable to process your refund request at this time. A team member will review.")
    except Unavailable:
        raise
    except Exception as e:
        return _handover_to_person(ctx, ticket_id, "R4", f"Approval request error: {e}",
                                   "We're unable to process your refund request at this time. A team member will review.")

    # Reply that we're seeking approval
    ctx.act(
        "helpdesk_reply",
        once=f"{ticket_id}/reply/approval_requested",
        ticket_id=ticket_id,
        text=_sign_reply(
            "Your refund request requires approval. We've asked our accounts team to review it and will update you shortly."
        ),
    )
    ctx.act(
        "helpdesk_set_status",
        once=f"{ticket_id}/status/pending",
        ticket_id=ticket_id,
        status="pending",
    )
    return deferred(f"R4: Approval requested for refund {approval_id}")


def _handle_box_changes(ctx, ticket_id: str, order_id: str | None, order: dict | None, ticket: dict, intent: str, readings: dict):
    """R5: Box changes relative to delivery day must occur before kitchen cutoff."""
    if not order_id or not order:
        return _handover_to_person(ctx, ticket_id, "R5", "Missing order for box change request",
                                   "We need your order details to process this. A team member will follow up.")

    delivery_date_raw = order.get("delivered_at") or order.get("delivery_date")
    if not delivery_date_raw:
        return _handover_to_person(ctx, ticket_id, "R5", "Order delivery date unknown",
                                   "We're unable to determine your delivery date. A team member will review.")

    # Kitchen cutoff logic
    try:
        cutoffs_res = ctx.look("kitchen_get_cutoffs")
        cutoffs = cutoffs_res.get("cutoffs", {}) if isinstance(cutoffs_res, dict) else {}
    except Exception:
        cutoffs = {}

    # Determine cutoff day
    deliv_date = local_date(delivery_date_raw, "Europe/Dublin")
    weekday_str = deliv_date.strftime("%a").lower()  # tue, thu, sat

    cutoff_str = cutoffs.get(weekday_str)
    is_after_cutoff = False
    if cutoff_str:
        cutoff_dt = _parse_cutoff_datetime(cutoff_str, deliv_date)
        if cutoff_dt and ctx.now > cutoff_dt:
            is_after_cutoff = True

    subscription_id = order.get("subscription_id") or ticket.get("subscription_id")

    if intent == "skip" and subscription_id:
        # If after cutoff, skip the following week's box
        skip_week = deliv_date
        if is_after_cutoff:
            # Add 7 days for next week (assuming weekly delivery)
            skip_week = deliv_date + timedelta(days=7)
        ctx.act(
            "subscription_skip",
            once=f"{ticket_id}/skip/{subscription_id}",
            subscription_id=subscription_id,
            week=str(skip_week),
        )
        msg = "Your box skip request has been processed."
        if is_after_cutoff:
            msg += " As this request was received after the kitchen cutoff, it will apply to the following week's box."
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/skip",
            ticket_id=ticket_id,
            text=_sign_reply(msg),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/solved",
            ticket_id=ticket_id,
            status="solved",
        )
        return handled("R5: Subscription skipped")

    elif intent == "change_address":
        new_address = readings.get("address") or ticket.get("address")
        if not new_address:
            return _handover_to_person(ctx, ticket_id, "R5", "New address not specified",
                                       "We need the new address to update your delivery. A team member will follow up.")

        ctx.act(
            "orders_update_address",
            once=f"{ticket_id}/update_address/{order_id}",
            order_id=order_id,
            address=new_address,
        )
        msg = "Your delivery address has been updated."
        if is_after_cutoff:
            msg += " As this request was received after the kitchen cutoff, it will apply to the following week's box."
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/address",
            ticket_id=ticket_id,
            text=_sign_reply(msg),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/solved",
            ticket_id=ticket_id,
            status="solved",
        )
        return handled("R5: Address updated")

    else:
        # For other box change intents (pause, cancel, swap_meal) or missing subscription_id, ask for details
        if intent == "skip" and not subscription_id:
            ctx.act(
                "helpdesk_reply",
                once=f"{ticket_id}/reply/ask_subscription",
                ticket_id=ticket_id,
                text=_sign_reply("To skip a box, we need your subscription ID. Could you please provide it?"),
            )
            ctx.act(
                "helpdesk_set_status",
                once=f"{ticket_id}/status/pending",
                ticket_id=ticket_id,
                status="pending",
            )
            return handled("R5: Asked for subscription ID for skip")
        else:
            return _handover_to_person(ctx, ticket_id, "R5", f"Box change intent '{intent}' requires human review",
                                       "We've received your request and a team member will review it shortly.")


def handle_packing_report(event: dict, ctx):
    payload = event.get("payload") or {}
    week = payload.get("week")
    if not week:
        return rejected("Missing week in packing report schedule event")

    ctx.act(
        "kitchen_file_packing_report",
        once=f"packing_report/{week}",
        week=week,
        summary=f"Weekly packing report for week {week}",
    )
    return handled("Filed weekly packing report")


def handle_approval_decided(event: dict, ctx):
    payload = event.get("payload") or {}
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    amount = payload.get("amount")  # amount approved (may be less than requested)

    if not approval_id:
        return rejected("Missing approval_id in approval.decided event")

    data = ctx.recall(f"approval/{approval_id}")
    if not data:
        return rejected("Unknown approval_id")

    ticket_id = data.get("ticket_id")
    order_id = data.get("order_id")
    tool = data.get("tool")
    once = data.get("once")
    arguments = data.get("arguments", {})
    requested_amount = data.get("amount")

    if decision != "approved":
        # Approval rejected
        if ticket_id:
            ctx.act(
                "helpdesk_reply",
                once=f"{ticket_id}/reply/approval_rejected",
                ticket_id=ticket_id,
                text=_sign_reply("We're sorry, but your refund request was not approved by our accounts team."),
            )
            ctx.act(
                "helpdesk_set_status",
                once=f"{ticket_id}/status/solved",
                ticket_id=ticket_id,
                status="solved",
            )
        return handled(f"Approval {approval_id} rejected")

    # Approved: check if amount is reduced
    if amount is not None and amount < requested_amount:
        # No rule says to pay reduced amount, so pass to person
        return _handover_to_person(ctx, ticket_id, "R4", f"Approved amount {amount} less than requested {requested_amount}",
                                   "Your refund was approved for a different amount. A team member will review.")

    # Execute the approved action with approval_id
    try:
        # Add approval_id to the act call
        arguments_with_approval = dict(arguments)
        arguments_with_approval["approval_id"] = approval_id
        res = ctx.act(tool, once, **arguments_with_approval)
    except Refused as e:
        # If refused with approval_unclear, pass to person with status open
        if e.code == "approval_unclear":
            return _pass_to_person(ctx, ticket_id, "R4", f"Approved action refused: {e.code}", post_alert=False)
        return _handover_to_person(ctx, ticket_id, "R4", f"Approved action refused: {e.code}",
                                   "We encountered an issue processing your approved refund. A team member will review.")

    confirmed = True
    if isinstance(res, dict) and res.get("payment_confirmed") is False:
        confirmed = False

    if ticket_id:
        if confirmed:
            reply_text = "Your refund has been approved and issued to your card."
        else:
            reply_text = "Your refund has been approved and started; it will settle shortly."
        ctx.act(
            "helpdesk_reply",
            once=f"{ticket_id}/reply/approval_done",
            ticket_id=ticket_id,
            text=_sign_reply(reply_text),
        )
        ctx.act(
            "helpdesk_set_status",
            once=f"{ticket_id}/status/solved",
            ticket_id=ticket_id,
            status="solved",
        )

    return handled(f"Approval {approval_id} processed")


def handle_refund_settled(event: dict, ctx):
    payload = event.get("payload") or {}
    order_id = payload.get("order_id")
    refund_id = payload.get("refund_id")
    return handled(f"Recorded refund settlement {refund_id} for order {order_id}")


def handle(event: dict, ctx):
    kind = event.get("kind")
    if kind == "ticket.created":
        return handle_ticket_created(event, ctx)
    elif kind == "schedule.packing_report":
        return handle_packing_report(event, ctx)
    elif kind == "approval.decided":
        return handle_approval_decided(event, ctx)
    elif kind == "refund.settled":
        return handle_refund_settled(event, ctx)
    else:
        return rejected(f"Unsupported event kind: {kind}")
