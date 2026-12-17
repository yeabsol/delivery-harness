"""What counts as proof that a payment was completed.

A payment is recorded as done only if the answer, or a later event, has the service's own id of this very payment, such as `refund_id`, together
with a final status that belongs to it. A completed order, a "request received", a ticket number or a matching amount prove nothing. Sim Hours settles a refund about 30 virtual minutes after it was accepted and reports that as `refund.settled`.
"""

from __future__ import annotations

import json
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


def moves_money(name: str, tool: dict[str, Any] | None) -> bool:
    """Wider: everything with which money or credit can leave, such as cancelling a paid order. Needs a decision about approvals. The answer of a
    cancellation says "cancelled", not "paid", so it is confirmed like any other change."""
    fields = _changes(name, tool)
    return fields is not None and (makes_payment(name, tool) or any(AMOUNT.search(f) for f in fields) or any(
        _MONEY_FIELD.search(f) and (not isinstance(s, dict) or s.get("type") in (None, "integer", "number")) for f, s in fields.items()) or bool(
        _MONEY_WORDS.search(name) or _MONEY_TEXT.search((tool or {}).get("description") or "")))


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
    if not same_amount(part, arguments):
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


def _word(text: str) -> str:
    return re.sub(r"[\s-]+", "_", text.strip().lower())


def same_amount(payload: dict[str, Any], arguments: dict[str, Any]) -> bool:
    told, sent = ([v for k, v in x.items() if AMOUNT.search(str(k)) and type(v) in (int, float)] for x in (payload, arguments))
    return not told or not sent or bool(set(told) & set(sent))


def note_settlement(store, product_id: str, payload: dict[str, Any], descriptions: dict[str, str] | None = None) -> list[str]:
    """Completes the open payments that this event confirms, such as refund.settled. Returns their keys. The event is kept under its ids, also for a
    payment whose answer is still on its way."""
    for key, value in payload.items() if isinstance(payload, dict) else ():
        if _ID.search(str(key)) and type(value) in (str, int) and any(_STATUS.search(str(k)) for k in payload):
            old = store.get_state(product_id, f"_settled/{value}") or []
            if payload not in old:
                store.put_state(product_id, f"_settled/{value}", [*old, payload][-5:], "world")
    done = []
    for row in store.open_actions(product_id):
        answer, arguments = json.loads(row["result_json"])["value"], json.loads(row["arguments_json"] or "{}")
        about = (descriptions or {}).get(row["action"]) or ""
        if settled_before(store, product_id, answer, arguments, row["action"], about):
            store.finish_action(product_id, row["idempotency_key"], {"value": answer | {"status": "settled", "payment_confirmed": True}})
            done.append(row["idempotency_key"])
    return done


def settled_before(store, product_id: str, answer: Any, arguments: dict[str, Any], tool: str, description: str = "") -> bool:
    """Did an event of the world report the payment in this answer as completed? The same proof is asked of the event as of an answer."""
    ids = references(answer, arguments, tool, description)
    return any(proof(event, arguments, tool, description) == "done" and ids & references(event, arguments, tool, description)
               for found in ids for event in store.get_state(product_id, f"_settled/{found}") or [])
