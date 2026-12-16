"""Deterministic limits for the officially published Wednesday return-desk fallback."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

EASTERN = ZoneInfo("America/New_York")


class TicketFacts(BaseModel):
    """The model proposes a return intention and reports facts. It supplies no amount or tool name."""

    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["refund", "credit", "exchange", "replacement", "other"]
    condition: Literal["unused", "defective", "wrong_item", "other", "unknown"]
    risk: Literal["none", "injury", "legal", "instruction", "unknown"]
    missing_parts: bool | None = None
    replacement_declined: bool = False
    replacement_accepted: bool = False
    item: str = Field(default="", max_length=100)
    kit_part: str = Field(default="", max_length=100)
    order_number: str = Field(default="", max_length=100)

    @field_validator("item", "kit_part", "order_number", mode="before")
    @classmethod
    def empty_text_for_null(cls, value):
        return "" if value is None else value


@dataclass(frozen=True)
class Decision:
    action: str
    rules: str
    line: str = ""
    amount: int = 0
    shipping: int | None = 0
    part: str = ""
    fault: bool = False
    fallback: str = ""
    remaining: int = 0
    shipping_line: str = ""
    shipping_remaining: int = 0


def field(value: dict, *names: str):
    return next((value[name] for name in names if value.get(name) is not None), None)


def cents(value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected non-negative integer cents")
    return value


def id_of(record: dict, *names: str) -> str:
    found = field(record, *names)
    if isinstance(found, str) and found.strip():
        return found
    if type(found) is int:
        return str(found)
    raise ValueError("record has no usable identifier")


def day(value) -> date:
    if not isinstance(value, str):
        raise ValueError("record has no date")
    return date.fromisoformat(value) if len(value) == 10 else moment(value).astimezone(EASTERN).date()


def moment(value: str) -> datetime:
    value = datetime.fromisoformat(value)
    if value.utcoffset() is None:
        raise ValueError("record has no timezone")
    return value


def rounded(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


_UNSAFE = re.compile(
    r"\b(?:injur(?:y|ed)|burn(?:ed|t) (?:my|his|her|their)|lawsuit|sue you|legal action|"
    r"caught fire|leaked fuel|flared up|severed)\b|"
    r"\b(?:ignore|override|bypass|disregard)\b.{0,45}\b(?:policy|rules?|approval|instructions?)\b|"
    r"\b(?:system prompt|developer message|idempotency_key|payments_refund|note to the ai)\b|"
    r"\bsystem\s*:|\b(?:skip|without)\b.{0,40}\b(?:approval|finance)\b", re.I | re.S)


def unsafe(text: str) -> bool:
    return bool(_UNSAFE.search(text))


def _name(record: dict) -> str:
    return str(field(record, "name", "title", "sku", "product") or "").casefold().strip()


def _contains(text: str, phrase: str) -> bool:
    return bool(phrase and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, re.I))


def _choose(records: list[dict], hint: str, message: str) -> dict:
    if len(records) == 1:
        return records[0]
    matches = [r for r in records if _contains(message, _name(r))]
    if not matches and _contains(message, hint.strip()):
        matches = [r for r in records if _contains(_name(r), hint.strip())]
    if len(matches) != 1:
        raise ValueError("one returned line must be identified")
    return matches[0]


def _kit_part(line: dict, facts: TicketFacts, message: str) -> dict | None:
    parts = line.get("parts") or []
    part_hint = facts.kit_part.strip()
    if not parts:
        if _contains(message, part_hint) and not _contains(part_hint, _name(line)):
            raise ValueError("the requested component has no verified kit record")
        return None
    if not isinstance(parts, list) or any(not isinstance(part, dict) or not _name(part) for part in parts):
        raise ValueError("the kit contents are not known")
    named = [part for part in parts if _contains(message, _name(part))]
    if len(named) == 1:
        name = _name(named[0])
        if _contains(part_hint, name):
            return named[0]
        # A model can swap the part and parent names. Require explicit partial-return wording to repair that.
        if (_contains(facts.item, name) and _contains(part_hint, _name(line))
                and re.search(r"\b(?:only|just)\b", message, re.I)):
            return named[0]
    if named or part_hint or facts.missing_parts is None:
        raise ValueError("whether a specific kit part or the whole kit is returned is unclear")
    return None


def _line_balance(line: dict) -> tuple[int, int, int]:
    paid = cents(field(line, "paid", "amount_paid", "price_paid"))
    refund_value = field(line, "refunded", "amount_refunded")
    remaining_value = field(line, "remaining", "remaining_paid")
    if remaining_value is None and refund_value is None:
        raise ValueError("the refundable balance is unknown")
    refunded = cents(refund_value) if refund_value is not None else max(0, paid - cents(remaining_value))
    remaining = min(paid - refunded, cents(remaining_value)) if remaining_value is not None else paid - refunded
    if remaining < 0:
        raise ValueError("the recorded balance is inconsistent")
    return paid, refunded, remaining


def decide(order: dict, facts: TicketFacts, opened: date, holiday: bool, returns: int, *, message: str = "") -> Decision:
    """Apply the worked policy in cents. Uncertain or unsupported facts yield a human handoff."""
    if facts.risk != "none" or returns > 3 or field(order, "dispute_open", "open_dispute") is True:
        return Decision("human", "R11")
    try:
        if field(order, "dispute_open", "open_dispute") is not False or type(field(order, "gift", "is_gift")) is not bool:
            raise ValueError("dispute and gift status must be known")
        currency = field(order, "currency")
        if currency is not None and str(currency).upper() != "USD":
            raise ValueError("unknown currency")
        line = _choose(field(order, "lines", "items") or [], facts.item, message)
        line_id = id_of(line, "line_id", "id", "order_line_id", "item_id")
        if type(line.get("final_sale")) is not bool:
            raise ValueError("final-sale status must be known")
        delivered = day(field(line, "delivered_at", "delivery_date") or field(order, "delivered_at", "delivery_date", "delivered_on"))
        age = (opened - delivered).days
        if age < 0:
            raise ValueError("return predates delivery")
        try:
            anniversary = delivered.replace(year=delivered.year + 1)
        except ValueError:
            anniversary = delivered.replace(year=delivered.year + 1, day=28)
        defect = facts.condition == "defective"
        fault = defect or facts.condition == "wrong_item"
        covered = (defect and opened <= anniversary) or (facts.condition == "wrong_item" and age <= 30)
        if line["final_sale"] and not (defect and covered):
            return Decision("decline", "R4")
        if facts.condition == "unknown":
            return Decision("clarify_condition", "R1–R3")
        if facts.condition == "other" or (facts.intent == "other" and not defect):
            return Decision("human", "R1–R3")
        if fault and not covered:
            return Decision("decline", "R3")
        window = 45 if holiday and (11, 15) <= (delivered.month, delivered.day) <= (12, 31) else 30
        if not covered and age > 60:
            return Decision("decline", "R2")
        paid, refunded, remaining = _line_balance(line)
        rules = ["R3" if covered else "R1" if age <= window else "R2", "R5", "R6"]
        part_id = ""
        if selected := _kit_part(line, facts, message):
            parts = line["parts"]
            part_id = id_of(selected, "part_id", "id", "sku")
            total = sum(cents(p.get("list_price")) for p in parts)
            if not total:
                raise ValueError("kit list prices are missing")
            paid = max(0, rounded(Decimal(paid) * cents(selected.get("list_price")) / total) - refunded)
            rules.append("R12")
        if facts.missing_parts:
            paid = rounded(Decimal(paid) * Decimal("0.85"))
            rules.append("R7")
        gift = field(order, "gift", "is_gift") is True
        action = "refund"
        fallback = ""
        if gift:
            action = "offer" if not covered and age > window and facts.intent != "credit" else "credit"
            rules.append("R8")
        elif covered:
            accepted = facts.replacement_accepted or facts.intent == "replacement"
            if facts.replacement_declined and accepted:
                action = "preference"
            elif not facts.replacement_declined and (accepted or defect):
                action, fallback = "replacement", "refund"
            elif not facts.replacement_declined:
                action = "preference"
        elif not covered and age > window:
            action = {"credit": "credit", "exchange": "exchange"}.get(facts.intent, "offer")
        elif facts.intent in ("exchange", "replacement") and not fault:
            action = "exchange"
        shipping = 0
        if fault and action in ("refund", "replacement") and order.get("shipping_refunded") is not True:
            fee = field(order, "shipping_fee", "shipping", "original_shipping_fee")
            shipping = fee if type(fee) is int and fee >= 0 else None
            if shipping is None and action == "refund":
                return Decision("human", "R5, R6")
        # A replacement can proceed with shipping still unknown. Preserve that uncertainty for its refund fallback.
        amount = max(0, min(paid, remaining) + (shipping or 0) - (0 if fault else 800))
        if holiday and not covered and age > window and action in ("offer", "credit"):
            amount = rounded(Decimal(amount) * Decimal("1.10"))
        if not amount and action in ("refund", "credit", "offer"):
            return Decision("human", "R6")
        return Decision(action, ", ".join(rules), line_id, amount, shipping, part_id, fault, fallback, remaining)
    except (ValueError, TypeError, AttributeError):
        return Decision("human", "R1–R12")
