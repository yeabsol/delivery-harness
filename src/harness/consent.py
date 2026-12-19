"""The approval record: what exactly a person agreed to, and whether it covers the payment that is about to be sent.

approvals.py settles the policy before a product is built. This module applies it to each payment. An approval belongs to one case and one
action, with its ids, amount, currency and the policy under which it was asked for. The harness writes that down when the approval is
requested, and compares it when the money is about to move. Nothing here trusts what the app says afterwards.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import asdict, replace
from decimal import Decimal
from typing import Any

from .approvals import PLACES, ROUTE, approval_unit, convert, same_place, service_unit, snake
from .identity import CURRENCY, FREE_TEXT, NOT_A_CASE, Unconnected, belongs, distinctive, event_facts, identities, known_for, named_in_payment, names_a_record, payees
from .mold import Guard
from .payments import AMOUNT

RECORD = re.compile(r"(?:^|_)(?:id|number|no|key|ref|reference)$", re.I)
_COUNT = re.compile(r"(?:^|_)(?:items?|count|quantity|qty|number|id|no|percent|rate|code|days)$", re.I)
_SIGNS = {"$": "USD", "US$": "USD", "â‚¬": "EUR", "Â£": "GBP"}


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
    codes = _currencies(values)
    return next(iter(codes)) if len(codes) == 1 else None


def _currencies(values: Any) -> set[str]:
    return {_SIGNS.get(v.strip().upper(), v.strip().upper())
            for k, v in (values.items() if isinstance(values, dict) else ())
            if CURRENCY.search(snake(str(k))) and isinstance(v, str) and v.strip()}


def ids(values: dict[str, Any]) -> dict[str, str]:
    return {str(k): str(v) for k, v in values.items() if RECORD.search(str(k)) and not NOT_A_CASE.search(str(k))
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
    facts = event_facts(kind, payload) if not approval else {"records": (record or {}).get("records") or {}, "people": (record or {}).get("people") or [], "texts": []}
    named = {k: set(v) for k, v in facts["records"].items()}
    store.put_state(product_id, f"_event/{request_id}", {"kind": kind, "approval": approval, "case": case, **facts}, "harness")
    if case and not approval and store.get_state(product_id, first := _first(case)) is None:
        store.put_state(product_id, first, version, "harness")
    if not approval:
        _seen(store, product_id, named, version)


def _marks(records: dict[str, Any]) -> list[str]:
    """Where the version of a record is kept: by its kind, and by its value alone if that is distinctive, because services name the same record
    differently."""
    return [name for kind, values in sorted(records.items()) for value in sorted(values) for name in (
        f"_record/{kind}/{value}", *([f"_record/*/{value}"] if distinctive(value) else []))]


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


def transaction(arguments: dict[str, Any], schema: dict[str, Any] | None, known: set[str] = frozenset()) -> dict[str, set[str]]:
    """The records that a payment is for. Denied if the service has an argument for one and the call leaves it open."""
    records, open_ = named_in_payment(arguments, schema, known)
    if open_:
        raise Denied("approval_unclear", f"the payment does not say what it is for; name one of {open_}")
    return records


_TICKET_PAYMENT_EVENTS = frozenset({"ticket.created"})
_LEGACY_PAYMENT_EVENTS = _TICKET_PAYMENT_EVENTS | {"message.created", "loan.returned"}


def ticket_payment_world(mold: dict[str, Any]) -> bool:
    return any(event.get("kind") == "ticket.created" for event in mold.get("events") or [])


def payment_event(instance, request_id: str, *, continuation: bool = True) -> None:
    """Only case creation and the decision of a recorded case approval can authorize payment."""
    event = instance.store.get_state(instance.product_id, f"_event/{request_id}") or {}
    kind = event.get("kind")
    if not kind:
        raise Denied("approval_unclear", "nobody knows the event that this payment is for")
    accepted = _TICKET_PAYMENT_EVENTS if instance.ticket_payments_only else _LEGACY_PAYMENT_EVENTS
    if kind in accepted:
        return
    if kind == "approval.decided" and continuation and event.get("approval"):
        approval = instance.store.approval_record(instance.product_id, str(event["approval"]))
        if approval and approval.get("source_event") in accepted:
            return
    raise Denied("approval_unclear", "The event has no authority to request an approval or move money.")


def payment_records(instance, request_id: str, arguments: dict[str, Any], schema: dict[str, Any] | None) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The records and people that this payment is for. Denied unless all of them belong to the case of its event: the event of one loan never pays
    for another one, however the service calls it."""
    payment_event(instance, request_id)
    known = known_for(instance.store, instance.product_id, request_id)
    records = transaction(arguments, schema, known.seen if known else frozenset())
    people = payees({k: v for k, v in arguments.items() if not names_a_record(snake(k))})
    try:
        belongs(known, records, people)
    except Unconnected as error:
        raise Denied("approval_unclear", str(error)) from None
    return records, people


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
    payment_event(instance, request_id, continuation=False)
    action = {k: v for k, v in approves["arguments"].items() if v is not None}
    paid, people = payment_records(instance, request_id, action, tools.get(approves["tool"]))
    named = {k: set(v) for k, v in records_of(instance.store, instance.product_id, request_id).items()}
    for kind, values in paid.items():  # the decision comes as an event of its own, and belongs to all of them
        named.setdefault(kind, set()).update(values)
    versions, guards = terms(instance, case, key_of(approves["tool"], approves["once"]), paid)
    if old := unknown_to(instance, versions, approves["tool"]):
        raise Denied("not_in_policy", f"this case belongs to version {old}, whose policy does not allow {approves['tool']}; a person has to take it")
    guard = next((g for g in guards if g.tool == approves["tool"] and g.approval_tool == tool), None)
    if guard is None:
        raise Denied("approval_unclear", f"{tool} does not approve {approves['tool']}")
    amount = action.get(guard.amount_field) if guard.amount_field else None
    if guard.amount_field and not number(amount):
        raise Denied("approval_unclear", f"approves has no readable {guard.amount_field}")
    asks, units = None, None
    if guard.approval_amount_field and amount is not None:
        asked, (unit, other) = arguments.get(guard.approval_amount_field), (units := _units_of(guard, tools))
        if unit is None or other is None:
            raise Denied("approval_unclear", f"nobody knows in which unit {guard.tool if unit is None else tool} counts money; a person has to take the case")
        asks = convert(amount, unit, other)
        field = (((tools.get(tool) or {}).get("input_schema") or {}).get("properties") or {}).get(guard.approval_amount_field) or {}
        if asks is None or field.get("type") == "integer" and not isinstance(asks, int):
            raise Denied("approval_unclear", f"{amount} of {guard.tool} cannot be written exactly in the unit of {tool}; a person has to take the case")
        if not number(asked) or asked not in (asks, amount):  # the same number in the payment's unit is converted, never sent as it is
            raise Denied("approval_unclear", f"the request asks for {asked}, but the action would pay {amount}, which is {asks} for {tool}")
    if len(_currencies(arguments)) > 1 or len(_currencies(action)) > 1:
        raise Denied("approval_unclear", "The approval or payment names conflicting currencies")
    said, meant = currency_in(arguments), currency_in(action) or guard.currency
    if said and meant and said != meant:
        raise Denied("approval_unclear", f"the request speaks of {said}, but the action would pay {meant}")
    source_event = instance.store.get_state(instance.product_id, f"_event/{request_id}")["kind"]
    return {"source_event": source_event, "case": case, "records": {k: sorted(v) for k, v in named.items()}, "people": sorted(set().union(*people.values())), "asks": asks, "units": units, "policy": {"version": "+".join(versions), "guard": snapshot(guard)}, "amount": amount, "currency": meant or said,
                     "action": {"tool": guard.tool, "key": key_of(guard.tool, approves["once"]), "arguments": action}}


def _units_of(guard: Guard, tools: dict[str, Any]) -> tuple[Any, Any]:
    """In which units the payment service and the approval service count money. Discovery wrote both down; a guard from before that is read again."""
    unit = service_unit(guard.tool, guard.amount_field, tools, [], explicit=True) if guard.unit is None else None if guard.unit == "unknown" else guard.unit
    other = approval_unit(str(guard.approval_tool), guard.approval_amount_field, tuple(unit) if unit else None, tools, []) if guard.approval_unit is None else (
        None if guard.approval_unit == "unknown" else guard.approval_unit)
    said = service_unit(str(guard.approval_tool), guard.approval_amount_field, tools, [], explicit=True)
    return unit, None if other and said and said[0] != other[0] else other  # the service changed since discovery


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
        places = PLACES.get(currency, 2)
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
        if name == asked:  # make_record compared it, and what is sent is in the unit of this service
            return True
        if CURRENCY.search(snake(name)):
            if currency_in({name: value}) != record["currency"]:
                raise Denied("approval_unclear", f"the request says {name} {value}, but the action would pay in {record['currency']}")
            return True
        if number(value) and AMOUNT.search(name) and not _COUNT.search(name):
            if value != (right := record["amount"] if record.get("asks") is None else record["asks"]):
                raise Denied("approval_unclear", f"the request says {name} {value}, but the action would pay {right}")
            return True
        named = identities({name: value})
        for kind, values in named.items():
            if kind in about and not values <= about[kind]:
                raise Denied("approval_unclear", f"the request names {name} {value}, but the action is for {', '.join(sorted(about[kind]))}")
        return bool(named) and all(kind in about for kind in named)

    route, sent, use = _route(record["policy"]["guard"], fields), {}, []
    if asked and record.get("asks") is not None:
        arguments = arguments | {asked: record["asks"]}
    for name, value in (arguments | {n: v for n, v in route.items() if arguments.get(n) is None}).items():
        if value is None:
            continue
        if ROUTE.search(snake(name)):  # it says who is asked, and that is the client's decision, not the app's
            if name in route:
                if not same_place(value, route[name]):
                    raise Denied("approval_route", f"the client wants this approval in {name} {route[name]}, not in {value}")
                sent[name] = route[name]
            elif name in needed:
                raise Denied("approval_route", f"nobody settled the {name} of this approval; a person has to take the case")
        elif checked(name, value) or name in needed and value in ((fields.get(name) or {}).get("enum") or ()):
            sent[name] = value
        elif name in needed:
            if not isinstance(value, str) or (fields.get(name) or {}).get("type", "string") != "string" or "enum" in (fields.get(name) or {}) or names_a_record(snake(name)):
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


def _route(guard: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    """Where the client wants this request: what discovery settled, or the only value that the service knows."""
    only = {n: f["enum"][0] for n, f in fields.items() if ROUTE.search(snake(n)) and isinstance(f, dict) and len(f.get("enum") or ()) == 1}
    return only | {n: v for n, v in (guard.get("approval_route") or {}).items() if n in fields and v not in (None, "")}


def _told(decision: dict[str, Any], record: dict[str, Any]) -> list[Any]:
    """The amounts that the decision names, in the unit of the payment. A person may approve less than was asked for."""
    unit, other = record.get("units") or (None, None)
    for source in (decision, decision.get("data")):
        if isinstance(source, dict) and (found := [(k, v) for k, v in source.items() if re.fullmatch(r"(?:approved_|decided_)?amount(?:_cents|_minor(?:_units)?)?", snake(str(k)))
                                                  and v is not None]):
            if not unit or not other or not all(number(v) for _, v in found):
                return [v for _, v in found]
            # An amount that cannot be converted proves nothing, so it stays in the list as None and the payment is held.
            return [convert(v, [True, other[1]] if re.search(r"cents|minor", snake(str(k)), re.I) else other, unit) for k, v in found]
    return []


def _words(value: Any) -> set[str]:
    plain = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().casefold()
    return {w for w in re.findall(r"[a-z0-9]+", plain.partition("@")[0]) if len(w) > 2 or w.isdigit()}


def _decided_rightly(decision: dict[str, Any], guard: Guard) -> None:
    """A yes counts only from somebody whom the client lets approve, and from the place where the client wants to be asked."""
    inner = decision.get("data") if isinstance(decision.get("data"), dict) else {}
    said = {snake(k): v for k, v in {**inner, **decision}.items() if type(v) in (str, int)}
    for name, place in (guard.approval_route or {}).items():
        if (found := said.get(snake(name))) is not None and not same_place(found, place):
            raise Denied("approval_route", f"the decision came from {name} {found}; the client wants it in {place}")
    if guard.approvers:
        by = next((v for k in ("by", "approved_by", "decided_by", "approver", "approver_id", "user") if (v := said.get(k)) not in (None, "")), None)
        allowed = [str(p.get("name") or p.get("id")) for p in guard.approvers]
        if by is None:
            raise Denied("approval_required", f"the decision does not say who gave it; only {', '.join(allowed)} may")
        given = _words(by)
        if not any(given and (given <= _words(p.get("name")) | _words(p.get("id")) or given == _words(p.get("role"))) for p in guard.approvers):
            raise Denied("approval_required", f"{by} may not approve this; only {', '.join(allowed)} may")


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
    _decided_rightly(decision, guard)
    inner = decision.get("data")
    if len(_currencies(arguments)) > 1:
        raise Denied("approval_required", "The payment names conflicting currencies")
    paid = currency_in(arguments) or guard.currency
    currencies = _currencies(decision) | _currencies(inner) | ({record["currency"]} - {None})
    if currencies and currencies != {paid}:
        raise Denied("approval_required", f"the approval is for {' and '.join(sorted(currencies))}, the payment is in {paid or 'an unnamed currency'}")
    if guard.amount_field:
        amount, limits = arguments.get(guard.amount_field), [record["amount"], *_told(decision, record)]
        if not all(map(number, limits)) or not number(amount) or amount > min(limits):
            raise Denied("approval_required", f"{amount} is more than the approved {min(limits) if all(map(number, limits)) else 'amount'}")


# --- limits ----------------------------------------------------------------------------------------------------------------
def within_limit(instance, guard: Guard, case: Case, arguments: dict[str, Any], key: str) -> bool:
    """Is this payment free of an approval? Only with a settled limit, in the currency of the limit, and with everything that the same case
    already got, if the policy adds it up."""
    amount = arguments.get(guard.amount_field) if guard.amount_field else None
    if guard.limit is None or not number(amount) or amount < 0:
        return False
    if any(CURRENCY.search(snake(str(k))) for k in arguments) and (guard.currency is None or currency_in(arguments) != guard.currency):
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
