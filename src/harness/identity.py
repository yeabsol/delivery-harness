"""Which records an event and a payment name, and whether the client's own services connect the two.

Services name one record in many ways: loan_id, loanRef, {"loan": {"id": ...}} or a plain `target`. An event of one case must never pay for
another one, so every record of a payment has to be named by the event itself, or be found from it: through what the client's services answered
for this event, and through the number that the person wrote in the message. What nothing connects is held.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .approvals import snake
from .payments import AMOUNT

CURRENCY = re.compile(r"(?:^|_)currency(?:_code)?$", re.I)
NOT_A_CASE = re.compile(r"^(?:event|request|webhook|delivery|message_uuid|idempotency|approval|run|product)_?(?:id|key|ref)?$", re.I)
# Arguments that only explain something to a person. Their wording may differ; everything else has to be the same.
FREE_TEXT = re.compile(r"(?:^|_)(?:subject|title|text|message|body|reason|note|notes|memo|comment|comments|description|summary|details|explanation|justification|remark)$", re.I)
PERSON = re.compile(r"^(?:customer|member|user|account|client|contact|guest|person|shop|store|channel|agent|staff)(?:_|$)", re.I)
_PAYEE = re.compile(r"^(?:customer|member|user|account|client|contact|guest|person|recipient|payee|beneficiary|buyer|sender|from|email|phone)(?:_(?:id|number|no|email|phone|uuid))?$")
# A person or a catalogue entry has many cases, so it does not say which one. Texts that a product makes itself, such as payment_reference, count
# only if the service has nothing better.
_IDENTITY = re.compile(r"(?:^|_)(?:ids?|uuid|guid|identifier|numbers?|no|refs?|reference|key)$")
_NOUN = r"(?:case|order|ticket|loan|booking|return|claim|invoice|rental|subscription|reservation|delivery|parcel|agreement|contract|deposit|charge|payment|transaction|policy)"
_NAMED = re.compile(rf"(?:^|_){_NOUN}(?:_code)?s?$")
_SHARED = re.compile(r"^(?:product|sku|variant|category|plan|location|warehouse|tenant|org|organization|approver|manager|employee|currency|country|reason)(?:_|$)")
OWN_TEXT = re.compile(r"^(?:(?:external|client|merchant|internal|idempotency|our|your|own|payment|refund)_)?(?:ref|reference|key|number|no)$")
# What a person writes to us. It leads to the business record, and is none itself.
_TALK = re.compile(r"^(?:message|ticket|conversation|thread|chat|email|mail|inbox|desk|inquiry|complaint)s?$")
_TICK = re.compile(r"^(?:job|schedule|batch|shift|day|report|task|cron|tick|period|run)$")  # an event of the clock, about no case at all
_WRAPPER = re.compile(r"^(?:data|results?|response|body|payload|answer|items?|records?|entries|rows|list|found|value)$")


def _kind(name: str) -> str:
    return re.sub(r"(?:_(?:ids?|uuid|guid|identifier|numbers?|no|refs?|reference|key|code)|s)$", "", name) or name


def names_a_record(name: str) -> bool:
    return (_IDENTITY.search(name) or _NAMED.search(name)) is not None and not (
        NOT_A_CASE.search(name) or PERSON.search(name) or _SHARED.search(name) or _IDENTITY.fullmatch(name) and name in ("id", "ids"))


def identities(values: Any, owner: str = "") -> dict[str, set[str]]:
    """The records that an event or a call names, by kind: loan_id, loanRef and {"loan": {"id": ...}} all name a loan."""
    found: dict[str, set[str]] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        name = snake(key)
        name = f"{owner}_{name}" if owner and _IDENTITY.fullmatch(name) else name
        if isinstance(value, dict) and not owner:
            for kind, inner in identities(value, name).items():
                found.setdefault(kind, set()).update(inner)
        elif names_a_record(name):
            for one in value if isinstance(value, list) else [value]:
                if type(one) in (str, int) and str(one).strip():
                    found.setdefault(_kind(name) if not OWN_TEXT.search(name) else name, set()).add(str(one).strip())
    return found


def distinctive(value: str) -> bool:
    """Can this value alone say which record is meant? 7 cannot; L-7 can."""
    return len(value) > 5 or re.search(r"[A-Za-z].*\d|\d.*[A-Za-z]|[A-Za-z0-9][-_/:.#][A-Za-z0-9]", value) is not None or re.fullmatch(r"(?!19|20)\d{4,}", value) is not None


_CHOICE = re.compile(r"(?:^|_)(?:method|type|mode|status|state|way|speed|priority|source|destination|language|locale|country|tier|level|action|option|carrier|unit|label|tag|"
                     r"format|version|code|name)$")  # a word out of a list, unless it looks like a number of something
_OTHER = (FREE_TEXT, AMOUNT, CURRENCY, PERSON, _SHARED, NOT_A_CASE, re.compile(r"(?:^|_)(?:date|time|day|on|at|until|email|phone|id)$"))


def named_in_payment(arguments: dict[str, Any], schema: dict[str, Any] | None, known: set[str] = frozenset()) -> tuple[dict[str, set[str]], list[str]]:
    """The records that this payment is for, read from the arguments that the service itself defines, and the record arguments that the call leaves
    open although it names nothing else. A text such as `target` counts if the service needs it and it is no free text and no choice, or if its value is
    one of the records that were seen (`known`)."""
    inputs = (schema or {}).get("input_schema") or {}
    fields, needed = inputs.get("properties") or {}, inputs.get("required") or []
    found = identities(arguments)
    for name, value in arguments.items():
        plain, about = snake(name), fields.get(name) or {}
        if type(value) not in (str, int) or names_a_record(plain) or "enum" in about or "format" in about or any(p.search(plain) for p in _OTHER):
            continue
        looks = type(value) is str and name in needed and re.fullmatch(r"(?=.*\d)[^\s@]+" if _CHOICE.search(plain) else r"[^\s@]+", value.strip())
        if looks or str(value).strip() in known and distinctive(str(value).strip()):
            found.setdefault(plain, set()).add(str(value).strip())
    better = {k: v for k, v in found.items() if not OWN_TEXT.search(k)}
    return better or found, [] if better else [n for n in fields if names_a_record(snake(n)) and not OWN_TEXT.search(snake(n))]


def payees(values: Any) -> dict[str, set[str]]:
    """The people whom these values name: by customer_id and the like, or by an address."""
    found: dict[str, set[str]] = {}
    for key, value in values.items() if isinstance(values, dict) else ():
        name = snake(key)
        if isinstance(value, dict):
            inner = {f"{name}_id" if k == "id" else k: v for k, v in value.items()} if PERSON.search(f"{name}_") else value
            for kind, some in payees(inner).items():
                found.setdefault(kind, set()).update(some)
        elif type(value) in (str, int) and str(value).strip() and (_PAYEE.search(name) and name not in ("from", "sender", "email") or re.fullmatch(r"[^\s@]+@[^\s@]+", str(value).strip())) and not FREE_TEXT.search(name):
            found.setdefault("address" if "@" in str(value) else re.sub(r"_(?:id|number|no|ref|uuid)$", "", name), set()).add(str(value).strip().casefold())
    return found


# --- what the services answered ------------------------------------------------------------------------------------------------
@dataclass
class _Part:
    """One object in an answer, with the records, people and texts that stand directly in it."""

    records: dict[str, set[str]]
    people: set[str]
    texts: list[str]
    asked: set[str]  # the arguments of the call that brought it, in small letters
    asked_records: dict[str, set[str]]
    message_words: list[str]
    sender: set[str]
    owner: set[str]
    inside: _Part | None = None
    linked: bool = field(default=False)


def _parts(value: Any, owner: str, asked: tuple[set[str], dict[str, set[str]]], inside: _Part | None, given: set[str]) -> Iterator[_Part]:
    """`given`: what the app itself put into a call that changes something. An answer that repeats it proves nothing."""
    if isinstance(value, list):
        for one in value:
            yield from _parts(one, owner, asked, inside, given)
        return
    if not isinstance(value, dict):
        return
    flat = {k: v for k, v in value.items() if not isinstance(v, dict) and not (isinstance(v, list) and any(isinstance(x, (dict, list)) for x in v))}
    if "id" in value and type(value["id"]) in (str, int) and not re.search(r"^(?:event|request)$", owner):
        flat = flat | {f"{owner}_id": value["id"]} if f"{owner}_id" not in value else flat
    records = {k: kept for k, v in identities(flat).items() if (kept := v - given)}
    part = _Part(records, set().union(*payees({k: v for k, v in value.items() if not isinstance(v, list)}).values()) - given,
                 [v for v in flat.values() if isinstance(v, str) and " " in v.strip() and v not in given], *asked,
                 [v for k, v in flat.items() if snake(k) in ("text", "body", "content", "subject") and isinstance(v, str)],
                 _contacts(value, _SENDER), _contacts(value, _OWNER), inside)
    yield part
    for key, inner in value.items():
        if isinstance(inner, (dict, list)) and inner is not flat.get(key):
            name = snake(key)
            if by_number(inner):  # {"lines": {"L1": {...}}}: the records stand under their own numbers
                inner = [{f"{_kind(name)}_id": number} | one for number, one in inner.items()]
            yield from _parts(inner, owner if _WRAPPER.search(name) else _kind(name), asked, part, given)


def _around(part: _Part) -> Iterator[_Part]:
    while part := part.inside:
        yield part


def by_number(value: Any) -> bool:
    return isinstance(value, dict) and bool(value) and all(isinstance(one, dict) and re.search(r"\d|^[A-Z][A-Z0-9_-]+$", str(number)) for number, one in value.items())


def _mentions(text: str, value: str) -> bool:
    """Did the person write this number? L-101, l101 and "L 101" are the same one."""
    parts = re.findall(r"[^\W_]+", value.casefold())
    return bool(parts) and re.search(
        r"(?<![^\W_])" + r"[\W_]*".join(map(re.escape, parts)) + r"(?![^\W_])", text.casefold()) is not None


@dataclass
class Known:
    """What belongs to the case of one event: its records by kind, its people, and all records that were seen at all."""

    records: dict[str, set[str]]
    people: set[str]
    seen: set[str]
    exact: set[str]  # kinds for which other values are excluded
    several: set[str] = field(default_factory=set)
    verified: dict[str, set[str]] | None = None  # records of the right person, but nothing says which of them is meant


def event_facts(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    texts: list[str] = []

    def walk(value: Any) -> None:
        for one in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
            if isinstance(one, (dict, list)):
                walk(one)
            elif isinstance(one, str) and " " in one.strip():
                texts.append(one)
    walk(payload)
    records, word = identities(payload), _kind(next((w for w in re.split(r"[._\W]+", kind.lower()) if w), ""))
    if word and word not in records and type(payload.get("id")) in (str, int) and names_a_record(f"{word}_id"):  # {"id": "L-1"} of loan.returned
        records[word] = {str(payload["id"])}
    return {"records": {k: sorted(v) for k, v in records.items()}, "people": sorted(set().union(*payees(payload).values())), "texts": texts}


_SENDER = re.compile(r"^(?:sender|from|requester|author|customer|account)(?:_(?:id|email))?$")
_OWNER = re.compile(r"^(?:owner|customer|account|member|subscriber|borrower|buyer|client|user)(?:_(?:id|email))?$")


def _contacts(row: dict[str, Any], fields: re.Pattern) -> set[str]:
    found = set()
    for name, value in row.items():
        name = snake(name)
        if not fields.fullmatch(name):
            continue
        entries = value.items() if isinstance(value, dict) else [(name, value)]
        for key, entry in entries:
            if type(entry) not in (str, int) or not str(entry).strip():
                continue
            entry = str(entry).strip()
            email_field = not isinstance(value, dict) or snake(key) == "email" or snake(key).endswith("_email")
            if email_field and re.fullmatch(r"[^\s@]+@[^\s@]+", entry):
                found.add("email:" + entry.casefold())
            elif (snake(key) == "id" or snake(key).endswith("_id")
                  or snake(key) in ("customer", "account", "member", "subscriber", "borrower", "buyer", "client", "user")
                  and distinctive(entry) and not re.search(r"\s", entry)):
                namespace = name.removesuffix("_id") if snake(key) == "id" else snake(key).removesuffix("_id")
                found.add(namespace + ":" + entry)
    return found


def _verified_for(parts: list[_Part], anchors: dict[str, set[str]], event_records: dict[str, set[str]], reached: dict[str, set[str]], hints: set[str]) -> dict[str, set[str]]:
    senders = set()
    words = []
    for part in parts:
        for node in (part, *_around(part)):
            if any(node.records.get(kind, set()) & ids and node.asked_records.get(kind, set()) & ids
                   for kind, ids in anchors.items()):
                if node is part or part.inside is node and not part.records:
                    senders.update(part.sender)
                    words.extend(part.message_words)
                break
    namespaces = {v.partition(":")[0] for v in senders}
    if not senders or len(namespaces) != len(senders):
        return {}
    matches: dict[str, set[str]] = {}
    conflicts: dict[str, set[str]] = {}
    for part in parts:
        branch = (part, *_around(part))
        if any(kind in reached and not ids & reached[kind] for node in branch for kind, ids in node.records.items()):
            continue
        owner = set()
        for node in branch:
            # Only components such as order lines inherit the enclosing record's ownership.
            # A nested business record must establish its own owner.
            if any(_TALK.fullmatch(kind) for kind in node.records):
                break
            if node.owner:
                owner = node.owner
                break
            if any(_NAMED.fullmatch(kind) for kind in node.records):
                break
        if owner:
            inconsistent = any(
                (left := {v for v in owner if v.startswith(prefix)})
                and (right := {v for v in senders if v.startswith(prefix)}) and not left <= right
                for prefix in {namespace + ":" for namespace in namespaces})
            target = matches if owner & senders and not inconsistent else conflicts
            for kind, ids in part.records.items():
                target.setdefault(kind, set()).update(ids)
    return {kind: {value for value in ids - conflicts.get(kind, set())
                   if value in event_records.get(kind, set()) or not any(_mentions(value, hint) for hint in hints)
                   or any(_mentions(text, value) for text in words)}
            for kind, ids in matches.items()}


def known_for(store, product_id: str, request_id: str) -> Known | None:
    """Follows the answers from the event to the records of its case. None if the harness knows no such event."""
    events = store.states(product_id, "_event/")
    here = events.get(f"_event/{request_id}")
    if here is None:
        return None
    mine = {k: set(v) for k, v in (here.get("records") or {}).items()}
    values = {v for vs in mine.values() for v in vs}
    # Earlier events of the same case looked things up that this one may not ask for again.
    same = {name.removeprefix("_event/"): e for name, e in events.items() if e is here or values and values & {v for vs in (e.get("records") or {}).values() for v in vs}}
    people, texts = {p for e in same.values() for p in e.get("people") or ()}, [t for e in same.values() for t in e.get("texts") or ()]
    parts: list[_Part] = []
    own_parts: list[_Part] = []
    primary = (here.get("case") or [None])[0]
    anchors = {k: v for k, v in mine.items() if k == "ticket"}
    for request in same:
        for answer in store.answers(product_id, request):
            if answer["own"]:  # what a change answers was chosen by the app, or is new: a reply id says nothing about the case
                continue
            args = {str(v).strip() for v in answer["arguments"].values() if type(v) in (str, int) and str(v).strip()}
            first, *tail = snake(answer["tool"]).split("_")
            topic = _kind(tail[-1] if tail and _NAMED.fullmatch(tail[-1]) else first)
            rows = list(_parts(answer["value"], topic, ({a.casefold() for a in args}, identities(answer["arguments"])), None, set()))
            parts.extend(rows)
            if (events[f"_event/{request}"].get("case") or [None])[0] == primary:
                own_parts.extend(rows)
    seen = {v for p in parts for vs in p.records.values() for v in vs} | values
    fixed = {k: set(v) for k, v in mine.items()}
    aliases = {kind for p in parts for kind, vs in p.records.items() if not OWN_TEXT.search(kind) for v in vs & values if distinctive(v)}

    def same_kind(kind: str) -> set[str] | None:
        if kind in fixed:
            return fixed[kind]
        return {v for k, vs in mine.items() for v in vs if any(v in p.records.get(kind, ()) for p in parts)} if kind in aliases else None

    def conflicts(part: _Part) -> bool:
        return any((about := same_kind(k)) and not vs & about for k, vs in part.records.items()) or part.inside is not None and conflicts(part.inside)

    reached: dict[str, set[str]] = {k: set(v) for k, v in mine.items()}

    def follow(test) -> None:
        moved = True
        while moved:
            moved = False
            for part in parts:
                if not part.linked and not conflicts(part) and (part.inside is not None and part.inside.linked or test(part)):
                    part.linked = moved = True
                    people.update(part.people)
                    texts.extend(part.texts)
                    for kind, vs in part.records.items():
                        allowed = same_kind(kind)
                        reached.setdefault(kind, set()).update(vs if allowed is None else vs & allowed)

    def by_record(part: _Part) -> bool:
        have = {v for vs in reached.values() for v in vs if distinctive(v)}

        def ours(named: dict[str, set[str]]) -> set[str]:
            return {v for k, vs in named.items() for v in vs if v in have or v in reached.get(k, ())}
        asked = {v for vs in part.asked_records.values() for v in vs}
        return bool(ours(part.records)) or (asked <= ours(part.asked_records) if asked else bool({v.casefold() for v in have} & part.asked))

    def settle() -> None:
        for kind, vs in reached.items():
            fixed.setdefault(kind, set(vs))

    follow(by_record)
    settle()
    several: set[str] = set()
    if not any(not _TALK.search(k) and not _TICK.search(k) and not OWN_TEXT.search(k) for k in fixed):  # the event itself names no business record
        def written(value: str) -> bool:
            return any(_mentions(t, value) for t in texts)
        named = [v for v in seen - values if distinctive(v) and written(v)]  # the number in the message, also before any service was asked about it
        for kind in {k for p in parts for k, vs in p.records.items() if vs & set(named)} - fixed.keys():
            fixed[kind] = {v for p in parts for v in p.records.get(kind, set()) & set(named)}  # it decides between the records of the same person
        for value in named:
            follow(lambda p, v=value: v.casefold() in p.asked or by_record(p) or any(v in vs for vs in p.records.values()))
        settle()
        before = [p for p in parts if p.linked]
        follow(lambda p: by_record(p) or bool(people & (p.asked | p.people)) or not people and not texts and all(map(_TICK.search, mine)))
        # What only the person connects: if that person has several such records, nobody knows yet which one is meant.
        found = [p for p in parts if p.linked and not any(p is b for b in before)]
        tops = [p for p in found if p.records and not any(a.records for a in _around(p))]
        for kind in {k for p in tops for k in p.records if not _TALK.search(k) and not OWN_TEXT.search(k)}:
            if len(set().union(*(p.records.get(kind, set()) for p in tops))) > 1:
                several |= {v for p in found for a in (p, *_around(p)) if any(a is t for t in tops) and kind in a.records for vs in p.records.values() for v in vs}
    if here.get("approval") and primary:
        anchors = {k: v for k, v in identities(dict([primary])).items() if k == "ticket"}
    hints = {str(value).strip() for request, event in same.items() if (event.get("case") or [None])[0] == primary
             for reading in store.readings_of(product_id, request) for value in (reading["found"] or {}).values()
             if type(value) in (str, int) and str(value).strip()} if anchors else set()
    ticket_case = here.get("kind") == "ticket.created" or bool(anchors)
    verified = _verified_for(own_parts, anchors, mine, reached, hints) if ticket_case else None
    return Known(reached, people, seen, set(fixed), several, verified)


class Unconnected(ValueError):
    pass


def belongs(known: Known | None, records: dict[str, set[str]], people: dict[str, set[str]]) -> None:
    """Raises Unconnected unless every record and person of a payment belongs to the case of its event."""
    if known is None:
        if records or people:
            raise Unconnected("nobody knows the event that this payment is for")
        return
    every = {v for vs in known.records.values() for v in vs}
    if unclear := {v for vs in records.values() for v in vs} & known.several:
        raise Unconnected(f"nothing says whether {', '.join(sorted(unclear))} or another record of the same person is meant; ask, or pass the case to a person")
    targets = {kind: values for kind, values in records.items() if not _TALK.fullmatch(kind)}
    if known.verified is not None:
        def verified(kind: str, value: str) -> bool:
            if kind in known.verified or names_a_record(kind):
                return value in known.verified.get(kind, set())
            return distinctive(value) and sum(value in values for values in known.verified.values()) == 1

        if not targets or any(not verified(kind, value) for kind, values in targets.items() for value in values):
            raise Unconnected("Payment ownership could not be verified against the sender's account or email. Pass the ticket to a person for review.")
    for kind, values in records.items():
        about = known.records.get(kind)
        if about and kind in known.exact or about and values & about:
            if not values <= about:
                raise Unconnected(f"this event is about {kind} {', '.join(sorted(about))}, but the payment is for {', '.join(sorted(values))}")
        elif OWN_TEXT.search(kind):  # a text that the product makes: it has to contain a record of this case
            if left := {v for v in values if v not in every and not any(_mentions(v, e) for e in every)}:
                raise Unconnected(f"nothing connects {kind} {', '.join(sorted(left))} with this event")
        elif left := {v for v in values if v not in every or not distinctive(v)}:
            raise Unconnected(f"nothing connects {kind} {', '.join(sorted(left))} with this event, which is about "
                              f"{', '.join(f'{k} {v}' for k, vs in sorted(known.records.items()) for v in sorted(vs)) or 'no record'}; "
                              "look the record up first, starting from what the event names")
    for kind, values in people.items():
        if not {v.casefold() for v in values} <= known.people:
            raise Unconnected(f"nothing connects {kind} {', '.join(sorted(values))} with this event; look the person up first, starting from what the event names")
