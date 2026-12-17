"""The approval record: what exactly a person agreed to, and whether it covers the payment that is about to be sent.

approvals.py settles the policy before a product is built. This module applies it to each payment. An approval belongs to one case and one
action, with its ids, amount, currency and the policy under which it was asked for. The harness writes that down when the approval is
requested, and compares it when the money is about to move. Nothing here trusts what the app says afterwards.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, replace
from decimal import Decimal
from typing import Any

from .approvals import service_unit
from .mold import Guard
from .payments import AMOUNT, _plain_key

RECORD = re.compile(r"(?:^|_)(?:id|number|no|key|ref|reference)$", re.I)
CURRENCY = re.compile(r"(?:^|_)currency(?:_code)?$", re.I)
_NOT_A_CASE = re.compile(r"^(?:event|request|webhook|delivery|message_uuid|idempotency|approval|run|product)_?(?:id|key|ref)?$", re.I)
# Arguments that only explain something to a person. Their wording may differ; everything else has to be the same.
FREE_TEXT = re.compile(r"(?:^|_)(?:subject|title|text|message|body|reason|note|notes|memo|comment|comments|description|summary|details|explanation|justification|remark)$", re.I)
_PERSON = re.compile(r"^(?:customer|member|user|account|client|contact|guest|person|shop|store|channel|agent|staff)(?:_|$)", re.I)
_COUNT = re.compile(r"(?:^|_)(?:items?|count|quantity|qty|number|id|no|percent|rate|code|days)$", re.I)
_PLACES = dict.fromkeys(("JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF", "RWF"), 0) | dict.fromkeys(("KWD", "BHD", "OMR", "JOD", "TND", "IQD", "LYD"), 3)
_SIGNS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP"}


class Denied(Exception):
    """No valid approval. `code` is the short reason that the app gets."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def snapshot(guard: Guard) -> dict[str, Any]:
    return json.loads(json.dumps(asdict(guard)))


def number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def currency_in(values: Any) -> str | None:
    """The currency that these arguments or this event name, as a code."""
    found = next((v for k, v in values.items() if CURRENCY.search(str(k)) and isinstance(v, str) and v.strip()), None) if isinstance(values, dict) else None
    return _SIGNS.get(found.strip().upper(), found.strip().upper()) if found else None


def ids(values: dict[str, Any]) -> dict[str, str]:
    return {str(k): str(v) for k, v in values.items() if RECORD.search(str(k)) and not _NOT_A_CASE.search(str(k))
            and type(v) in (str, int) and str(v).strip()}


Case = list[list[str]]  # [["ticket_id", "T-1"], ["order_id", "O-1"]]: the record that the case is about comes first


def _case(kind: str, payload: dict[str, Any]) -> Case:
    """`ticket.created` is about its ticket, whatever other records it names."""
    words = [w.rstrip("s") for w in re.split(r"[._\W]+", kind.lower()) if w]
    return sorted(([k, v] for k, v in ids(payload).items()), key=lambda pair: (
        re.split(r"[_\W]+", pair[0].lower())[0] not in words, not re.match(r"ticket|case|message|conversation|claim", pair[0], re.I), pair[0]))


# --- cases -------------------------------------------------------------------------------------------------------------
def note_event(store, product_id: str, request_id: str, kind: str, payload: dict[str, Any], version: str) -> None:
    """Which case a request belongs to, and under which version that case was first seen. A decision belongs to the case that asked for it."""
    approval = payload.get("approval_id") if kind == "approval.decided" else None
    record = store.approval_record(product_id, str(approval)) if approval else None
    case = record["case"] if record else [] if approval else _case(kind, payload)
    store.put_state(product_id, f"_event/{request_id}", {"kind": kind, "approval": approval, "case": case}, "harness")
    if case and not approval and store.get_state(product_id, first := _first(case)) is None:
        store.put_state(product_id, first, version, "harness")
    for name, value in case if not approval else ():
        if store.get_state(product_id, record := f"_record/{_plain_key(name)}/{value}") is None:
            store.put_state(product_id, record, version, "harness")


def case_of(store, product_id: str, request_id: str) -> Case:
    return (store.get_state(product_id, f"_event/{request_id}") or {}).get("case") or []


def _main(case: Case) -> list[str]:
    return case[0] if case else []


def _first(case: Case) -> str:
    return "_case/" + "/".join(_main(case))


def note_terms(instance) -> None:
    """Keeps the terms of this version where no app can write. Done when a version starts, so they are known before its first payment."""
    if instance.store.get_state(instance.product_id, name := f"_terms/{instance.version}") is None:
        instance.store.put_state(instance.product_id, name, [snapshot(g) for g in instance.guards], "harness")
    if instance.free is not None and instance.store.get_state(instance.product_id, name := f"_free/{instance.version}") is None:
        instance.store.put_state(instance.product_id, name, sorted(instance.free), "harness")


def check_record(instance, case: Case, tool: str, arguments: dict[str, Any]) -> None:
    """The event of one loan never pays for another one. If the event names no loan, and an older case already had this one, nobody can tell
    whether this is still that case: a payment that its policy does not know then waits for a person."""
    about = {_plain_key(name): value for name, value in case}
    for name, value in ids(arguments).items():
        if re.search(r"(?:^|_)(?:ref|reference|key)$", name, re.I):  # often a text that the product makes itself
            continue
        if about.get(_plain_key(name), value) != value:
            raise Denied("approval_unclear", f"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the payment is for {value}")
        opened = None if _plain_key(name) in about or _PERSON.search(name) else instance.store.get_state(instance.product_id, f"_record/{_plain_key(name)}/{value}")
        if opened and opened != instance.version and (instance.keeps is None or opened in instance.keeps) and not (allowed_before(instance, opened, tool) or any(
                g["tool"] == tool for g in instance.store.get_state(instance.product_id, f"_terms/{opened}") or ())):
            raise Denied("not_in_policy", f"{name} {value} belongs to a case from version {opened}, whose policy does not allow {tool}; a person has to take it")


def allowed_before(instance, version: str, tool: str) -> bool:
    """Did the policy of this case let the service through without a guard? If nobody said so, a payment that a later version introduced is for
    later cases, unless the client moved the older ones to the new policy. Then `terms` names the new version here."""
    return version == instance.version or tool in (instance.store.get_state(instance.product_id, f"_free/{version}") or ())


def terms(instance, case: Case, key: str | None = None) -> tuple[str, list[Guard]]:
    """The policy for this case: the one under which it was opened, unless the client moved older cases to the new terms. Without a known case
    the action itself is the case, so a payment that was held once cannot pass because the limit changed later. If nobody kept the terms of
    that version, every use needs an approval: the newer terms are not the ones that count."""
    store, product = instance.store, instance.product_id
    note_terms(instance)
    first = _first(case) if case else f"_case/action/{key}" if key else None
    opened = store.get_state(product, first) if first else None
    if first and opened is None:
        store.put_state(product, first, instance.version, "harness")
    if opened in (None, instance.version) or instance.keeps is not None and opened not in instance.keeps:
        return instance.version, instance.guards
    old = store.get_state(product, f"_terms/{opened}")
    if old is None:
        return opened, [replace(g, limit=None, unless=()) for g in instance.guards]
    return opened, [Guard(**{**g, "unless": tuple(g["unless"])}) for g in old]


# --- the record ---------------------------------------------------------------------------------------------------------
def make_record(instance, tool: str, arguments: dict[str, Any], approves: Any, request_id: str, key_of) -> dict[str, Any]:
    """What this approval request is for. The action is named in full, so the approval cannot serve for another one."""
    case = case_of(instance.store, instance.product_id, request_id)
    named = (approves.get("tool"), approves.get("once")) if isinstance(approves, dict) else (None, None)
    version, guards = terms(instance, case, key_of(*named) if all(isinstance(n, str) for n in named) else None)
    record: dict[str, Any] = {"case": case, "policy": {"version": version, "guard": None}, "action": None, "amount": None, "currency": None}
    if approves is None:  # its text would be the app's alone, and it could release nothing
        raise Denied("approval_unclear", "name in `approves` the action that this request is for")
    if not isinstance(approves, dict) or not isinstance(approves.get("tool"), str) or not approves.get("once") or not isinstance(approves.get("arguments"), dict):
        raise Denied("approval_unclear", "approves must name the tool, the `once` name and the arguments of the action that needs the approval")
    guard = next((g for g in guards if g.tool == approves["tool"] and g.approval_tool == tool), None)
    if guard is None:
        raise Denied("approval_unclear", f"{tool} does not approve {approves['tool']}")
    action = {k: v for k, v in approves["arguments"].items() if v is not None}
    about = {_plain_key(name): value for name, value in case}
    for name, value in ids(action).items():  # the event of one loan never asks for a payment of another one
        if about.get(_plain_key(name), value) != value:
            raise Denied("approval_unclear", f"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the action is for {value}")
    amount = action.get(guard.amount_field) if guard.amount_field else None
    if guard.amount_field and not number(amount):
        raise Denied("approval_unclear", f"approves has no readable {guard.amount_field}")
    if guard.approval_amount_field and amount is not None:
        asked = arguments.get(guard.approval_amount_field)
        if not number(asked) or asked != amount:
            raise Denied("approval_unclear", f"the request asks for {asked}, but the action would pay {amount}")
    said, meant = currency_in(arguments), currency_in(action) or guard.currency
    if said and meant and said != meant:
        raise Denied("approval_unclear", f"the request speaks of {said}, but the action would pay {meant}")
    return record | {"policy": {"version": version, "guard": snapshot(guard)}, "amount": amount, "currency": meant or said,
                     "action": {"tool": guard.tool, "key": key_of(guard.tool, approves["once"]), "arguments": action}}


def money_facts(record: dict[str, Any], tools: dict[str, Any]) -> dict[str, str]:
    """Each amount of the action as money, because 18000 alone can be 180 or 18,000 dollars. Held if nobody knows the unit."""
    action, guard, found = record["action"], record["policy"]["guard"] or {}, {}
    for name, value in action["arguments"].items():
        if not number(value) or name != guard.get("amount_field") and (not AMOUNT.search(name) or _COUNT.search(name)):
            continue
        unit = service_unit(action["tool"], name, tools, [])
        if name == guard.get("amount_field") and guard.get("unit"):
            settled = None if guard["unit"] == "unknown" else tuple(guard["unit"])
            unit = settled if not unit or not settled or unit[0] == settled[0] else None
        elif not unit and guard.get("unit") not in (None, "unknown"):
            unit = tuple(guard["unit"])
        if unit is None:
            raise Denied("approval_unclear", f"nobody knows in which unit {action['tool']} counts {name}; a person has to take the case")
        currency = record["currency"] or unit[1]
        places = _PLACES.get(currency or "", 2)
        exact = Decimal(str(value)).scaleb(-places if unit[0] else 0)
        shows = f"{exact:,.{places}f}" if exact == round(exact, places) else f"{exact:,f}"
        found[name] = f"= {shows} {currency or '(currency not named)'}"
    return found


def _fact(value: Any) -> str:
    """A value as it is shown. One that could read like a sentence of ours is put in quotation marks; nothing is shortened."""
    text = str(value)
    return text if not isinstance(value, (dict, list)) and re.fullmatch(r"[\w@.:+/#-]+", text) else json.dumps(value, ensure_ascii=False)


def shown(arguments: dict[str, Any], record: dict[str, Any] | None, tool: str, tools: dict[str, Any]) -> dict[str, Any]:
    """The request as the person sees it. Every word in it comes from the record that is compared again when the money moves. Text of the app is
    left out, and the request is held if the action cannot be shown completely or if another argument speaks of something else."""
    if not record or not record["action"]:
        return arguments
    action, inputs, money = record["action"], (tools.get(tool) or {}).get("input_schema") or {}, money_facts(record, tools)
    fields, needed = inputs.get("properties") or {}, inputs.get("required") or []
    facts = [f"{k}={_fact(v)}" + (f" [{money[k]}]" if k in money else "") for k, v in action["arguments"].items() if not FREE_TEXT.search(k)]
    facts += [f"currency={record['currency']}"] if record["currency"] and currency_in(action["arguments"]) is None else []
    text = f"To approve: {action['tool']}({', '.join(facts)})" + (f" for {', '.join(f'{k} {_fact(v)}' for k, v in record["case"])}" if record["case"] else "") + "."

    def prose(name: str, value: Any) -> bool:
        return "enum" not in (fields.get(name) or {}) and (FREE_TEXT.search(name) is not None or isinstance(value, (dict, list)) or isinstance(value, str) and (
            re.search(r"\s", value.strip()) is not None and not RECORD.search(name)))
    sent = {k: v for k, v in arguments.items() if not prose(k, v)}
    about = {_plain_key(k): {str(v)} for k, v in record["case"]}
    for name, value in ids(action["arguments"]).items():
        about.setdefault(_plain_key(name), set()).add(value)
    for name, value in ids(sent).items():
        if value not in about.get(_plain_key(name), {value}):
            raise Denied("approval_unclear", f"the request names {name} {value}, but the action is for {', '.join(sorted(about[_plain_key(name)]))}")
    for name, value in sent.items():
        if AMOUNT.search(name) and number(value) and value != record["amount"]:
            raise Denied("approval_unclear", f"the request says {name} {value}, but the action would pay {record['amount']}")
    places = [n for n in dict.fromkeys((*fields, *arguments)) if prose(n, arguments.get(n, "")) and (fields.get(n) or {}).get("type", "string") == "string"]
    if not places:
        raise Denied("approval_unclear", "the approval request has no text field, so nobody could read what the approval is for")
    use = [places[0], *(n for n in places[1:] if n in needed)]
    if missing := [n for n in arguments if n in needed and n not in sent and n not in use]:
        raise Denied("approval_unclear", f"{missing} cannot be written from the record")
    if any(isinstance(longest := (fields.get(n) or {}).get("maxLength"), int) and len(text) > longest for n in use):
        raise Denied("approval_unclear", "the details of the action do not fit into the approval request; a person has to take the case")
    return sent | dict.fromkeys(use, text)


def _told(decision: dict[str, Any]) -> list[Any]:
    """The amounts that the decision names. A person may approve less than was asked for."""
    for source in (decision, decision.get("data")):
        if isinstance(source, dict) and (found := [v for k, v in source.items() if re.fullmatch(r"(?:approved_|decided_)?amount(?:_cents|_minor)?", str(k), re.I)
                                                  and v is not None]):
            return found
    return []


def covers(instance, guard: Guard, version: str, case: Case, approval_id: str | None, arguments: dict[str, Any], key: str) -> None:
    """Raises Denied unless a person approved exactly this action: case, action and records, amount, currency, and policy."""
    store, product = instance.store, instance.product_id
    row = store.approval(product, str(approval_id)) if approval_id else None
    if not row or row["decision"] != "approved":
        raise Denied("approval_required", f"{guard.tool} has no approval that was given")
    record = store.approval_record(product, str(approval_id))
    if not record or not record["action"]:
        raise Denied("approval_required", "this approval does not name the action that it is for; name it in `approves` when you ask")
    action, decision = record["action"], json.loads(row["decided_json"] or "{}")
    if record["case"] and case and _main(record["case"]) != _main(case):
        raise Denied("approval_required", "this approval was given for another case")
    if action["tool"] != guard.tool or action["key"] != key:
        raise Denied("approval_required", f"this approval was given for {action['key']}, not for {key}")
    for name in sorted({*action["arguments"], *arguments} - {guard.amount_field}):  # everything but the amount and free text
        meant, sent = action["arguments"].get(name), arguments.get(name)
        if meant != sent and not (FREE_TEXT.search(name) and all(isinstance(v, str) and " " in v.strip() for v in (meant, sent))):
            raise Denied("approval_required", f"this approval was given for another {name}")
    if record["policy"]["guard"] != snapshot(guard):
        raise Denied("approval_required", f"this approval was given under policy {record['policy']['version']}; {version} has other terms for this case")
    paid, currencies = currency_in(arguments) or guard.currency, {currency_in(decision), record["currency"]} - {None}
    if currencies and currencies != {paid}:
        raise Denied("approval_required", f"the approval is for {' and '.join(sorted(currencies))}, the payment is in {paid or 'an unnamed currency'}")
    if guard.amount_field:
        amount, limits = arguments.get(guard.amount_field), [record["amount"], *_told(decision)]
        if not all(map(number, limits)) or not number(amount) or amount > min(limits):
            raise Denied("approval_required", f"{amount} is more than the approved {min(limits) if all(map(number, limits)) else 'amount'}")


# --- limits ----------------------------------------------------------------------------------------------------------------
def within_limit(instance, guard: Guard, case: Case, arguments: dict[str, Any], key: str) -> bool:
    """Is this payment free of an approval? Only with a settled limit, in the currency of the limit, and with everything that the same case
    already got, if the policy adds it up."""
    amount = arguments.get(guard.amount_field) if guard.amount_field else None
    if guard.limit is None or not number(amount) or amount < 0:
        return False
    if any(CURRENCY.search(str(k)) for k in arguments) and (guard.currency is None or currency_in(arguments) != guard.currency):
        return False
    if guard.per:
        owner = _owner(guard, case, arguments)
        if owner is None:
            return False
        amount += sum(p["amount"] for p in instance.store.case_payments(instance.product_id, guard.tool, owner) if p["key"] != key)
    return amount <= guard.limit


def _owner(guard: Guard, case: Case, arguments: dict[str, Any]) -> str | None:
    """The record whose payments are added up: an argument of the payment, or the record that the event names."""
    if guard.per == "case":
        return "/".join(_main(case)) or None
    value = arguments.get(guard.per, dict(case).get(guard.per))
    return f"{guard.per}/{value}" if type(value) in (str, int) and str(value).strip() else None


def reserve(instance, guards: list[Guard], case: Case, tool: str, arguments: dict[str, Any], key: str) -> None:
    """Counts a payment for its case before it is sent, so two payments at the same time cannot both fit under the limit."""
    for guard in guards:
        if guard.tool == tool and guard.per and guard.amount_field and (owner := _owner(guard, case, arguments)):
            instance.store.note_case_payment(instance.product_id, key, tool, owner, arguments[guard.amount_field])


async def exempt(instance, guard: Guard, arguments: dict[str, Any]) -> bool:
    """A conditional exemption counts only if the client's own records show every one of its conditions now. The harness asks for them itself."""
    for condition in guard.unless:
        asked = {name: arguments.get(source) for name, source in condition["args"].items()}
        if None in asked.values():
            return False
        found: Any = await instance.world.look(condition["tool"], asked)
        for part in condition["field"].split("."):
            found = found.get(part) if isinstance(found, dict) else None
        if found is None or type(found) is not type(condition["is"]) or found != condition["is"]:
            return False
    return bool(guard.unless)
