"""What counts as proof that a payment was completed.

A payment is recorded as done only if the answer, or a later event, has the service's own id of this very payment, such as `refund_id`, together
with a final status that belongs to it. A completed order, a "request received", a ticket number or a matching amount prove nothing. Sim Hours settles a refund about 30 virtual minutes after it was accepted and reports that as `refund.settled`.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from typing import Any, Literal

AMOUNT = re.compile(r"amount|cents|price|total|credit", re.I)
_PAYS = re.compile(r"(?:^|_)(?:refund|credit|charge|payout|pay|reimburse|transfer)(?:s|ed|ments?_(?:send|make|create))?(?:_|$)", re.I)
_MONEY_FIELD = re.compile(r"(?:^|_)(?:sum|value|fee|balance|money|usd|eur|dollars)(?:_|$)", re.I)
_MONEY_WORDS = re.compile(r"(?:^|_)(?:top_?ups?|gift_?cards?|vouchers?|coupons?|waive|capture|disburse|compensate|withdraw\w*|deposit|payments?|wallet)(?:_|$)", re.I)
_WRITES = re.compile(r"(?:^|_)(?:update|set|change|edit|quote|estimate|calculate|price|label|tag|note)(?:_|$)", re.I)
_TOP_UPS = re.compile(r"(?:^|_)(?:top_?ups?|gift_?cards?|capture|disburse|withdraw)(?:_|$)", re.I)
# What the service says that it does itself: its first word, or that money goes back.
_MONEY_TEXT = re.compile(r"^\W*(?:refunds?|pays?|credits?|charges?|reimburses?|transfers?|sends? money)\b|\bmoney back\b|"
                         r"\band (?:refunds?|pays?|credits?|charges?)\b", re.I)
_NOTICE = re.compile(r"^(?:helpdesk|desk|teamchat|chat)_(?:reply|note|post)$", re.I)
_STATUS = re.compile(r"^(?:\w+_)?(?:status|state|outcome)$", re.I)
_ID = re.compile(r"(?:^|_)(?:id|reference|ref)$", re.I)
_OPEN_TEXT = re.compile(r"\b(?:pending|processing|in progress|queued|scheduled|not yet|will be|awaiting|on hold|under review|later)\b", re.I)
# Words that only a completed payment has. Any other good word ("success", "processed", "issued") may speak of the request alone.
DONE = frozenset("settled completed complete succeeded paid paid_out refunded credited reimbursed transferred".split())
ACCEPTED = frozenset("pending processing in_progress queued accepted submitted scheduled initiated requested created received waiting authorized "
                     "open settling success successful ok processed issued posted executed confirmed captured done approved".split())
REFUSED = frozenset("declined rejected denied cancelled canceled void voided reversed refused expired failed".split())
Proof = Literal["done", "pending", "refused", "unclear"]


def _changes(name: str, tool: dict[str, Any] | None) -> dict[str, Any] | None:
    """The arguments of a service that changes something and does not only ask for an approval."""
    fields = ((tool or {}).get("input_schema") or {}).get("properties") or {}
    return fields if "idempotency_key" in fields and "approv" not in name.lower() else None


def makes_payment(name: str, tool: dict[str, Any] | None) -> bool:
    """A payment itself, by its name or because it takes an amount. Its answer must prove that it was completed. A service that only writes an
    amount down, such as a new price, pays nothing."""
    fields = _changes(name, tool)
    return fields is not None and (bool(_PAYS.search(name) or _TOP_UPS.search(name)) or any(AMOUNT.search(f) for f in fields) and not _WRITES.search(name))


def payment_amount_fields(name: str, tool: dict[str, Any] | None, declared: set[str]) -> set[str]:
    """A guard names the principal. For an unguarded payment use the service's numeric amount argument."""
    if declared or not makes_payment(name, tool):
        return declared
    fields = _changes(name, tool) or {}
    amounts = [field for field, schema in fields.items() if (AMOUNT.search(field) or _MONEY_FIELD.search(field))
               and isinstance(schema, dict) and schema.get("type") in ("integer", "number")]
    if "amount" in amounts:
        return {"amount"}
    return set(amounts[:1])


def positive_amount(value: Any) -> bool:
    return type(value) in (int, float) and value > 0 and (type(value) is int or math.isfinite(value))


def moves_money(name: str, tool: dict[str, Any] | None) -> bool:
    """Wider: everything with which money or credit can leave, such as cancelling a paid order. Needs a decision about approvals. The answer of a
    cancellation says "cancelled", not "paid", so it is confirmed like any other change."""
    fields = _changes(name, tool)
    return fields is not None and (makes_payment(name, tool) or any(AMOUNT.search(f) for f in fields) or any(
        _MONEY_FIELD.search(f) and (not isinstance(s, dict) or s.get("type") in (None, "integer", "number")) for f, s in fields.items()) or bool(
        _MONEY_WORDS.search(name) or not _NOTICE.fullmatch(name) and _MONEY_TEXT.search((tool or {}).get("description") or "")))


def _walk(value: Any, depth: int = 0) -> Iterator[tuple[int, str, Any]]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield depth, str(key).lower(), inner
            yield from _walk(inner, depth + 1)


_VERBS = {"refund": "refund", "credit": "credit", "charge": "charge", "payout": "payout", "pay": "payment", "payment": "payment", "reimburse": "reimbursement",
          "transfer": "transfer", "topup": "topup", "top_up": "topup", "gift_card": "gift_card", "giftcard": "gift_card", "capture": "capture",
          "disburse": "disbursement", "withdraw": "withdrawal"}


def payment_kinds(tool: str, description: str = "") -> set[str]:
    """What the service calls the payment that it makes: `payments_refund` makes a refund, so a `payment_id` in its answer is another payment."""
    def named(text: str) -> set[str]:
        return {kind for verb, kind in _VERBS.items() if re.search(rf"(?:^|_){verb}(?:s|ed|d)?(?:_|$)", text)}
    name = re.sub(r"[^a-z0-9]+", "_", tool.lower())
    return named(name.partition("_")[2]) or named(name) or named(re.sub(r"[^a-z0-9]+", "_", description.lower())) | {"payment"}


def _payment(result: Any, kinds: set[str], sent: set[str]) -> tuple[dict[str, Any], set[str], bool] | None:
    """The part of an answer that describes this payment, the payment's ids, and whether the part describes nothing else. None without an id that
    the service gave to this payment: the id of an order, a request or a ticket is not one, nor is one that the caller sent."""
    kind = "|".join(sorted(kinds))
    own = re.compile(rf"(?:store_)?(?:{kind})(?:_note|_transaction)?_(?:id|ref|reference|number)", re.I)
    for _ in range(5):
        if not isinstance(result, dict):
            return None
        inner = next((v for k, v in result.items() if re.fullmatch(kind, str(k), re.I) and isinstance(v, dict)), None)
        typed = any(str(result.get(k)).lower() in kinds for k in ("object", "type"))  # {"object": "refund", "id": ...}
        for part, alone in ((inner, True), (result, typed)):
            ids = {str(v) for k, v in (part or {}).items() if type(v) in (str, int) and str(v).strip() and str(v) not in sent and (
                own.fullmatch(str(k)) or alone and str(k).lower() in ("id", "reference", "ref"))}
            if ids:
                other = any(_ID.search(str(k)) and not own.fullmatch(str(k)) and str(k).lower() not in ("id", "reference", "ref") for k in part)
                return part, ids, alone or not other
        result = next((result[k] for k in ("data", "response", "result") if isinstance(result.get(k), dict)), None)
    return None


def references(result: Any, arguments: dict[str, Any], tool: str, description: str = "") -> set[str]:
    """The ids that the service gave this payment."""
    found = _payment(result, payment_kinds(tool, description), {str(v) for v in arguments.values()})
    return found[1] if found else set()


def proof(result: Any, arguments: dict[str, Any], tool: str, description: str = "") -> Proof:
    """`done` needs the payment's own id and a final status of the payment itself, and nothing in the answer that speaks against it.
    `pending`: the service names this payment, but not as completed. `unclear`: nothing shows that the answer is about this payment."""
    if not isinstance(result, dict) or not result:
        return "unclear"
    kinds, everything = payment_kinds(tool, description), list(_walk(result))
    if any(k in ("error", "errors") and v for _, k, v in everything) or any(k in ("ok", "success") and v is False for _, k, v in everything):
        return "unclear"
    found = _payment(result, kinds, {str(v) for v in arguments.values()})
    if not found:  # a plain refusal of this call needs no id; a cancelled order is something else
        bare = {_word(v) for k, v in result.items() if _STATUS.fullmatch(str(k)) and isinstance(v, str)}
        return "refused" if bare and bare <= {"declined", "denied", "refused", "rejected"} and not any(_ID.search(k) for _, k, _ in everything) else "unclear"
    part, _, alone = found
    for name, value in part.items():  # it speaks of another amount, currency, order or line than the call did
        if name in arguments and (AMOUNT.search(name) or _ID.search(name) or name == "currency") and value != arguments[name] and str(value) != str(arguments[name]):
            return "unclear"
    if not same_amount(part, arguments) or not _amounts_agree(result, part, kinds, arguments) or not same_payment(result, {}, arguments, amounts=False):  # the whole answer, not only the part about the refund
        return "unclear"
    named = {_word(v) for k, v in part.items() if isinstance(v, str) and re.fullmatch(rf"(?:{'|'.join(kinds)})_(?:status|state)", str(k), re.I)}
    plain = {_word(v) for k, v in part.items() if isinstance(v, str) and str(k).lower() in ("status", "state", "outcome")}
    states = named | plain
    if states - DONE - ACCEPTED - REFUSED:
        return "unclear"
    if states & REFUSED:
        return "refused" if named & REFUSED or alone and states <= REFUSED else "unclear"
    flags = [v for k, v in part.items() if str(k).lower() in ("settled", "completed", "paid", "refunded", "credited") and isinstance(v, bool)]
    waiting = not all(flags) or any(k in ("pending", "processing", "queued") and v is True for _, k, v in everything) or any(
        isinstance(v, str) and not _ID.search(k) and not _STATUS.search(k) and _OPEN_TEXT.search(v) for _, k, v in everything)
    # Next to the id of an order, "completed" may be the order's status. "settled" is what Sim Hours says of the refund.
    final = named and named <= DONE or plain and plain <= ({"settled"} if not alone else DONE)
    if final and states <= DONE and not waiting:
        return "done"
    if states or flags or waiting or any(AMOUNT.search(str(k)) for k in part):
        return "pending"
    return "unclear"


def _number(value: Any) -> float | None:
    if type(value) is str and re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", value):
        return float(value)
    return float(value) if type(value) in (int, float) else None


def _amounts_agree(result: Any, part: dict[str, Any], kinds: set[str], arguments: dict[str, Any]) -> bool:
    """Every amount that the answer gives for this payment must be the one that was sent: `refund_amount` anywhere, and a plain `amount` in the part about
    the payment or around it. Totals of an order, taxes and the like speak of something else. The same amount may also be given in the other unit."""
    sent = {n for k, v in arguments.items() if AMOUNT.search(str(k)) and (n := _number(v)) is not None}
    kind, unit = "|".join(sorted(kinds)), r"(?:_(?:cents|minor|minor_units))?"
    own, plain = re.compile(rf"(?:(?:{kind})_(?:amount|total|value)|amount_(?:{kind})(?:ed)?){unit}", re.I), re.compile(rf"(?:amount|cents){unit}", re.I)
    told: list[tuple[str, float]] = []

    def collect(value: Any, around: bool) -> None:
        for key, inner in value.items():
            if isinstance(inner, dict):
                collect(inner, around and str(key).lower() in ("data", "response", "result") or inner is part)
            elif isinstance(inner, list):
                for one in inner:
                    if isinstance(one, dict):
                        collect(one, False)
            elif (own.fullmatch(str(key)) or (around or value is part) and plain.fullmatch(str(key))) and (n := _number(inner)) is not None:
                told.append((str(key), n))
    collect(result, True)

    def agrees(name: str, value: float) -> bool:
        if value in sent:
            return True
        small = bool(re.search(r"cents|minor", name, re.I))  # the other unit counts only next to an amount that agrees exactly
        return any(n in sent and bool(re.search(r"cents|minor", k, re.I)) is not small for k, n in told) and any(
            abs(value - (s * 100 if small else s / 100)) < 1e-6 for s in sent)
    return not sent or all(agrees(*one) for one in told)


def _word(text: str) -> str:
    return re.sub(r"[\s-]+", "_", text.strip().lower())


def same_amount(payload: dict[str, Any], arguments: dict[str, Any]) -> bool:
    told, sent = ([v for k, v in x.items() if AMOUNT.search(str(k)) and type(v) in (int, float)] for x in (payload, arguments))
    return not told or not sent or bool(set(told) & set(sent))


def _plain_key(name: str) -> str:
    return re.sub(r"_(?:id|ref|reference|number|code|cents|minor)$", "", name.lower())


def _facts(values: Any) -> dict[str, set[str]]:
    """What an answer, an event or a call says about its payment: records, amounts, currency, by a name that does not depend on the spelling.
    A plain `order` counts as the order's id if the other side calls it that."""
    found: dict[str, set[str]] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        if isinstance(value, dict):
            for name, inner in _facts(value).items():
                found.setdefault(name if name != "id" else _plain_key(str(key)), set()).update(inner)
        elif type(value) in (str, int, float) and str(value).strip():
            name = _plain_key(str(key))
            if AMOUNT.search(str(key)) and type(value) in (int, float):
                found.setdefault("amount", set()).add(str(value + 0.0))
            elif name == "currency" or _ID.search(str(key)):
                found.setdefault(name, set()).add(str(value).upper() if name == "currency" else str(value))
            elif type(value) is str and " " not in value and re.fullmatch(r"order|ticket|loan|booking|return|claim|invoice|subscription|customer|member|line|account", name):
                found.setdefault(name, set()).add(value)
    return found


def same_payment(event: dict[str, Any], answer: Any, arguments: dict[str, Any], amounts: bool = True) -> bool:
    """Does the event contradict what we sent or what the service answered? Another order, amount or currency is another payment, whatever its id."""
    told = _facts(event)
    return all(not (told[name] - known[name]) for known in (_facts(answer), _facts(arguments)) for name in told.keys() & known.keys()
               if name not in ("event", "webhook", "request") and (amounts or name != "amount"))


_SETTLES = re.compile(r"settle|paid|complete|succe|refund|payment|payout|credit|charge|transfer|reimburse|top_?up", re.I)


def note_settlement(store, product_id: str, payload: dict[str, Any], descriptions: dict[str, str] | None = None, kind: str = "refund.settled") -> list[str]:
    """Completes the open payment that this event confirms, such as refund.settled. Returns its key. The event is kept under its ids, also for a
    payment whose answer is still on its way. The service's own answer is never rewritten: the event is stored beside it."""
    if not isinstance(payload, dict) or not _SETTLES.search(kind):  # a customer's message proves nothing, whatever it contains
        return []
    for key, value in payload.items():
        if _ID.search(str(key)) and type(value) in (str, int) and any(_STATUS.search(str(k)) for k in payload):
            old = store.get_state(product_id, f"_settled/{value}") or []
            if payload not in old:
                store.put_state(product_id, f"_settled/{value}", [*old, payload][-20:], "world")
    done = []
    for row in store.open_actions(product_id):
        stored, arguments = json.loads(row["result_json"]), json.loads(row["arguments_json"] or "{}")
        about = (descriptions or {}).get(row["action"]) or ""
        proven, event = confirm(store, product_id, row["idempotency_key"], stored["value"], arguments, row["action"], about)
        if proven:
            store.finish_action(product_id, row["idempotency_key"], stored | {"settlement": event})
            done.append(row["idempotency_key"])
    return done


def confirm(store, product_id: str, key: str, answer: Any, arguments: dict[str, Any], tool: str, description: str = "") -> tuple[bool, dict[str, Any] | None]:
    """Is this payment completed, by the service's answer or by an event of the world, whichever came first? The same proof is asked of both.
    One settlement completes one payment: an id that already proved another action of ours proves nothing here."""
    found = references(answer, arguments, tool, description)
    if not found:
        return False, None
    if proof(answer, arguments, tool, description) == "done":
        return store.claim_settlement(product_id, key, tool, found), None
    for event in (e for one in sorted(found) for e in store.get_state(product_id, f"_settled/{one}") or []):
        if proof(event, arguments, tool, description) == "done" and found & references(event, arguments, tool, description) and same_payment(
                event, answer, arguments) and store.claim_settlement(product_id, key, tool, found, event):
            return True, event
    return False, None
