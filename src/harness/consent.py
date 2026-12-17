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
from .payments import AMOUNT

RECORD = re.compile(r"(?:^|_)(?:id|number|no|key|ref|reference)$", re.I)
CURRENCY = re.compile(r"(?:^|_)currency(?:_code)?$", re.I)
_NOT_A_CASE = re.compile(r"^(?:event|request|webhook|delivery|message_uuid|idempotency|approval|run|product)_?(?:id|key|ref)?$", re.I)
# Arguments that only explain something to a person. Their wording may differ; everything else has to be the same.
FREE_TEXT = re.compile(r"(?:^|_)(?:subject|title|text|message|body|reason|note|notes|memo|comment|comments|description|summary|details|explanation|justification|remark)$", re.I)
_PERSON = re.compile(r"^(?:customer|member|user|account|client|contact|guest|person|shop|store|channel|agent|staff)(?:_|$)", re.I)
_ROUTE = re.compile(r"^(?:approval_)?(?:channel|approver|recipient|to|assignee|queue|group|team|manager|room|destination)(?:_(?:id|name|email|key))?$")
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


# Which record a payment is for. A person or a catalogue entry has many cases, so it does not say which one. Texts that a product makes itself,
# such as payment_reference, count only if the service has nothing better.
_IDENTITY = re.compile(r"(?:^|_)(?:ids?|uuid|guid|identifier|numbers?|no|refs?|reference|key)$")
_NOUN = r"(?:case|order|ticket|loan|booking|return|claim|invoice|rental|subscription|reservation|delivery|parcel|agreement|contract|deposit|charge|payment|transaction|policy)"
_NAMED = re.compile(rf"(?:^|_){_NOUN}(?:_code)?s?$")
_SHARED = re.compile(r"^(?:product|sku|variant|category|plan|location|warehouse|tenant|org|organization|approver|manager|employee|currency|country|reason)(?:_|$)")
_OWN_TEXT = re.compile(r"^(?:(?:external|client|merchant|internal|idempotency|our|your|own|payment|refund)_)?(?:ref|reference|key|number|no)$")


def _snake(name: Any) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[-.\s]+", "_", str(name)).lower()


def _kind(name: str) -> str:
    return re.sub(r"(?:_(?:ids?|uuid|guid|identifier|numbers?|no|refs?|reference|key|code)|s)$", "", name) or name


def _names_a_record(name: str) -> bool:
    return (_IDENTITY.search(name) or _NAMED.search(name)) is not None and not (
        _NOT_A_CASE.search(name) or _PERSON.search(name) or _SHARED.search(name) or _IDENTITY.fullmatch(name) and name in ("id", "ids"))


def identities(values: Any, owner: str = "") -> dict[str, set[str]]:
    """The records that an event or a call names, by kind: loan_id, loanRef and {"loan": {"id": ...}} all name a loan."""
    found: dict[str, set[str]] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        name = _snake(key)
        name = f"{owner}_{name}" if owner and _IDENTITY.fullmatch(name) else name
        if isinstance(value, dict) and not owner:
            for kind, inner in identities(value, name).items():
                found.setdefault(kind, set()).update(inner)
        elif _names_a_record(name):
            for one in value if isinstance(value, list) else [value]:
                if type(one) in (str, int) and str(one).strip():
                    found.setdefault(_kind(name) if not _OWN_TEXT.search(name) else name, set()).add(str(one).strip())
    return found


def transaction(arguments: dict[str, Any], schema: dict[str, Any] | None) -> dict[str, set[str]]:
    """The records that this payment is for, read from the arguments that the service itself defines. Denied if the service has such an argument
    and the call leaves it open."""
    inputs = (schema or {}).get("input_schema") or {}
    fields, needed = inputs.get("properties") or {}, inputs.get("required") or []
    found = identities(arguments)
    for name in needed:  # a required text such as `agreement` or `target` that holds an identifier
        value, plain, about = arguments.get(name), _snake(name), fields.get(name) or {}
        if type(value) is str and re.fullmatch(r"(?=.*\d)[^\s@]+", value) and "enum" not in about and "format" not in about and not _names_a_record(plain) and not any(
                p.search(plain) for p in (FREE_TEXT, AMOUNT, CURRENCY, _PERSON, _SHARED, _NOT_A_CASE, re.compile(r"(?:^|_)(?:date|time|day|on|at|until|email|phone|id)$"))):
            found.setdefault(plain, set()).add(value)
    better = {k: v for k, v in found.items() if not _OWN_TEXT.search(k)}
    open_ = [n for n in fields if _names_a_record(_snake(n)) and not _OWN_TEXT.search(_snake(n))]
    if open_ and not better:
        raise Denied("approval_unclear", f"the payment does not say what it is for; name one of {open_}")
    return better or found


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
    named = identities(payload) if not approval else {k: set(v) for k, v in ((record or {}).get("records") or {}).items()}
    store.put_state(product_id, f"_event/{request_id}", {"kind": kind, "approval": approval, "case": case, "records": {k: sorted(v) for k, v in named.items()}}, "harness")
    if case and not approval and store.get_state(product_id, first := _first(case)) is None:
        store.put_state(product_id, first, version, "harness")
    if not approval:
        _seen(store, product_id, named, version)


def _marks(records: dict[str, Any]) -> list[str]:
    """Where the version of a record is kept: by its kind, and by its value alone if that is distinctive, because services name the same record
    differently."""
    return [name for kind, values in sorted(records.items()) for value in sorted(values) for name in (
        f"_record/{kind}/{value}", *([f"_record/*/{value}"] if len(value) > 5 or re.search(r"[A-Za-z].*\d|\d.*[A-Za-z]", value) else []))]


def _seen(store, product_id: str, records: dict[str, Any], version: str) -> list[str]:
    """Under which versions these records were first seen. New ones belong to `version`."""
    known = {m: store.get_state(product_id, m) for m in _marks(records)}
    for mark in (m for m, v in known.items() if v is None):
        same = [known[m] for m in known if m.rpartition("/")[2] == mark.rpartition("/")[2] and known[m]]
        store.put_state(product_id, mark, same[0] if same else version, "harness")
    return sorted({v for v in known.values() if v})


def records_of(store, product_id: str, request_id: str) -> dict[str, list[str]]:
    event = store.get_state(product_id, f"_event/{request_id}") or {}
    return event["records"] if "records" in event else {k: sorted(v) for k, v in identities(dict(event.get("case") or [])).items()}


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


def same_records(named: dict[str, Any], payment: dict[str, set[str]]) -> None:
    """The event of one loan never pays for another one."""
    for kind, values in payment.items():
        if (about := set(named.get(kind) or ())) and not values <= about:
            raise Denied("approval_unclear", f"this event is about {kind} {', '.join(sorted(about))}, but the payment is for {', '.join(sorted(values))}")


def unknown_to(instance, versions: list[str], tool: str) -> str | None:
    """The first of these policies that says nothing about this payment. If nobody allowed it, a payment that a later version introduced is for
    later cases, unless the client moved the older ones to the new policy."""
    store, product = instance.store, instance.product_id
    for version in versions:
        kept = store.get_state(product, f"_terms/{version}")
        if version != instance.version and tool not in (store.get_state(product, f"_free/{version}") or ()) and not any(
                g["tool"] == tool for g in (kept if kept is not None else map(snapshot, instance.guards))):
            return version
    return None


def _guards_of(instance, version: str) -> list[Guard]:
    if version == instance.version:
        return instance.guards
    old = instance.store.get_state(instance.product_id, f"_terms/{version}")
    if old is None:  # nobody kept them, so every use needs an approval: the newer terms are not the ones that count
        return [replace(g, limit=None, unless=()) for g in instance.guards]
    return [Guard(**{**g, "unless": tuple(g["unless"])}) for g in old]


def _stricter(one: Guard, other: Guard) -> Guard:
    """One rule that satisfies both. What cannot be compared needs an approval every time."""
    if one == other:
        return one
    same = (one.currency, one.per, one.amount_field) == (other.currency, other.per, other.amount_field) and None not in (one.limit, other.limit)
    return replace(one, limit=min(one.limit, other.limit) if same else None, unless=())


def terms(instance, case: Case, key: str | None = None, records: dict[str, set[str]] | None = None) -> tuple[list[str], list[Guard]]:
    """The policies that count for this payment, and the guards that satisfy all of them. A payment belongs to the case of the record that it is
    for, also if a new message asks for it, and to the case of the event. Each case keeps the policy under which it was opened, unless the client
    moved older cases to the new one. Without any case the action itself is the case, so a payment that was held once cannot pass because the
    limit changed later."""
    store, product = instance.store, instance.product_id
    note_terms(instance)
    first = _first(case) if case else f"_case/action/{key}" if key else None
    opened = store.get_state(product, first) if first else None
    if first and opened is None:
        store.put_state(product, first, instance.version, "harness")
    opened = opened or instance.version
    found = [opened, *(_seen(store, product, records, opened) if records else [])]
    versions = sorted({instance.version if instance.keeps is not None and v not in instance.keeps else v for v in found}, key=lambda v: (v == instance.version, v))
    guards = _guards_of(instance, versions[0])
    for version in versions[1:]:
        more = _guards_of(instance, version)
        tools = list(dict.fromkeys(g.tool for g in [*guards, *more]))
        both = []
        for tool in tools:
            one, other = [g for g in guards if g.tool == tool], [g for g in more if g.tool == tool]
            both += [_stricter(other[0], one[0])] if len(one) == len(other) == 1 else [*other, *one]  # the later version knows today's services
        guards = both
    return versions, guards


# --- the record ---------------------------------------------------------------------------------------------------------
def make_record(instance, tool: str, arguments: dict[str, Any], approves: Any, request_id: str, key_of, tools: dict[str, Any]) -> dict[str, Any]:
    """What this approval request is for. The action is named in full, so the approval cannot serve for another one."""
    case = case_of(instance.store, instance.product_id, request_id)
    if approves is None:  # its text would be the app's alone, and it could release nothing
        raise Denied("approval_unclear", "name in `approves` the action that this request is for")
    if not isinstance(approves, dict) or not isinstance(approves.get("tool"), str) or not approves.get("once") or not isinstance(approves.get("arguments"), dict):
        raise Denied("approval_unclear", "approves must name the tool, the `once` name and the arguments of the action that needs the approval")
    action = {k: v for k, v in approves["arguments"].items() if v is not None}
    named, paid = records_of(instance.store, instance.product_id, request_id), transaction(action, tools.get(approves["tool"]))
    same_records(named, paid)
    versions, guards = terms(instance, case, key_of(approves["tool"], approves["once"]), paid)
    if old := unknown_to(instance, versions, approves["tool"]):
        raise Denied("not_in_policy", f"this case belongs to version {old}, whose policy does not allow {approves['tool']}; a person has to take it")
    guard = next((g for g in guards if g.tool == approves["tool"] and g.approval_tool == tool), None)
    if guard is None:
        raise Denied("approval_unclear", f"{tool} does not approve {approves['tool']}")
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
    return {"case": case, "records": named, "policy": {"version": "+".join(versions), "guard": snapshot(guard)}, "amount": amount, "currency": meant or said,
                     "action": {"tool": guard.tool, "key": key_of(guard.tool, approves["once"]), "arguments": action}}


def money_facts(record: dict[str, Any], tools: dict[str, Any]) -> dict[str, str]:
    """Each amount of the action as money, because 18000 alone can be 180 or 18,000 dollars. Held if nobody knows the unit."""
    action, guard, found = record["action"], record["policy"]["guard"] or {}, {}
    for name, value in action["arguments"].items():
        if not number(value) or name != guard.get("amount_field") and (not AMOUNT.search(name) or _COUNT.search(name)):
            continue
        says = service_unit(action["tool"], name, tools, [])  # may be a bare code, which settles only the currency
        unit = service_unit(action["tool"], name, tools, [], explicit=True)
        settled = guard.get("unit")
        if settled == "unknown" and name == guard.get("amount_field"):
            unit = None
        elif settled not in (None, "unknown"):
            if name == guard.get("amount_field") and unit and unit[0] != settled[0]:
                raise Denied("approval_unclear", f"{action['tool']} counts {name} in another unit than discovery found; a person has to take the case")
            unit = unit or tuple(settled)
        if unit is None:
            raise Denied("approval_unclear", f"nobody knows in which unit {action['tool']} counts {name}; a person has to take the case")
        currencies = {c for c in (record["currency"], unit[1], says and says[1], settled[1] if isinstance(settled, (list, tuple)) else None) if c}
        if len(currencies) != 1:
            raise Denied("approval_unclear", f"the currency of {name} is {'not known' if not currencies else 'contradictory: ' + ', '.join(sorted(currencies))}; "
                                             "a person has to take the case")
        currency = next(iter(currencies))
        places = _PLACES.get(currency, 2)
        exact = Decimal(str(value)).scaleb(-places if unit[0] else 0)
        shows = f"{exact:,.{places}f}" if exact == round(exact, places) else f"{exact:,f}"
        found[name] = f"= {shows} {currency}"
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

    about: dict[str, set[str]] = {k: set(v) for k, v in (record.get("records") or {}).items()}
    for source in (dict(record["case"]), action["arguments"]):
        for kind, values in identities(source).items():
            about.setdefault(kind, set()).update(values)
    asked = (record["policy"]["guard"] or {}).get("approval_amount_field")

    def checked(name: str, value: Any) -> bool:
        """Is this argument proven by the record? One that contradicts it holds the request."""
        if name == asked:  # make_record compared it
            return True
        if CURRENCY.search(name):
            if currency_in({name: value}) != record["currency"]:
                raise Denied("approval_unclear", f"the request says {name} {value}, but the action would pay in {record['currency']}")
            return True
        if number(value) and AMOUNT.search(name) and not _COUNT.search(name):
            if value != record["amount"]:
                raise Denied("approval_unclear", f"the request says {name} {value}, but the action would pay {record['amount']}")
            return True
        named = identities({name: value})
        for kind, values in named.items():
            if kind in about and not values <= about[kind]:
                raise Denied("approval_unclear", f"the request names {name} {value}, but the action is for {', '.join(sorted(about[kind]))}")
        return bool(named) and all(kind in about for kind in named)

    def where(name: str, value: Any) -> bool:  # it says who is asked, not what for
        return _ROUTE.search(_snake(name)) is not None and type(value) in (str, int) and not re.search(r"\s", str(value).strip())

    sent, use = {}, []
    for name, value in arguments.items():
        if value is None:
            continue
        if checked(name, value) or where(name, value) or name in needed and value in ((fields.get(name) or {}).get("enum") or ()):
            sent[name] = value
        elif name in needed:
            if not isinstance(value, str) or (fields.get(name) or {}).get("type", "string") != "string" or "enum" in (fields.get(name) or {}) or _names_a_record(_snake(name)):
                raise Denied("approval_unclear", f"nothing confirms {name}, which the approval request needs; a person has to take the case")
            use.append(name)
    if not any(FREE_TEXT.search(n) for n in use):  # the text goes where a person reads it
        use += [n for n in dict.fromkeys((*fields, *arguments)) if FREE_TEXT.search(n) and n not in sent and "enum" not in (fields.get(n) or {})
                and (fields.get(n) or {}).get("type", "string") == "string"][:1]
    if not use:
        raise Denied("approval_unclear", "the approval request has no text field, so nobody could read what the approval is for")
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
