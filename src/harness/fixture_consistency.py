"""Consistency checks for synthetic examiner data, independent of live authorization."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .approvals import snake
from .identity import _mentions, distinctive, identities, named_in_payment

_TEXT_FIELDS = ("text", "body", "content")
_ACTOR = re.compile(r"^(?:from|sender|author|requester)(?:_(?:id|email|address))?$")
_OWNER = re.compile(r"^(?:owner|customer|member|borrower|account|client|buyer|claimant|user|recipient|email)(?:_(?:id|email|address))?$")
_READ_SUFFIX = re.compile(r"_(?:provided|mentioned|given|stated|extracted|from_text)$")
_EXPLICIT_ID = re.compile(r"(?:^|_)(?:ids?|uuid|guid|identifier|numbers?|no|refs?|reference|key|code)$")


def record_keys(value: Any) -> dict[str, set[str]]:
    """Typed identifiers in a fixture row. A generic id is useful within a collection."""
    def identifiers(obj: Any) -> dict[str, Any]:
        if not isinstance(obj, dict):
            return {}
        return {name: identifiers(field) if isinstance(field, dict) else field for name, field in obj.items()
                if isinstance(field, dict) or _EXPLICIT_ID.search(snake(name))
                or isinstance(field, str) and bool(re.search(r"[A-Za-z]", field)) and distinctive(field)}

    # A bare numeric field such as deposit or charge is an amount, even when the noun could name a record.
    keys = identities(identifiers(value))
    if isinstance(value, dict) and type(value.get("id")) in (str, int) and str(value["id"]).strip():
        keys["id"] = {str(value["id"]).strip()}
    return {kind: {v.casefold() for v in values} for kind, values in keys.items()}


def _contacts(value: Any, roles: re.Pattern[str]) -> dict[str, set[str]]:
    contacts: dict[str, set[str]] = {}
    if not isinstance(value, dict):
        return contacts
    for key, field in value.items():
        name = snake(key)
        if roles.fullmatch(name):
            details = field.items() if isinstance(field, dict) else [(name, field)]
            for label, candidate in details:
                if type(candidate) not in (str, int) or not (text := str(candidate).strip().casefold()):
                    continue
                if "@" in text:
                    contacts.setdefault("email", set()).add(text)
                elif snake(label) == "id" or snake(label).endswith("_id"):
                    contacts.setdefault("id", set()).add(text)
        elif isinstance(field, dict):
            for kind, nested in _contacts(field, roles).items():
                contacts.setdefault(kind, set()).update(nested)
    return contacts


def _has_contact(value: Any, roles: re.Pattern[str]) -> bool:
    if not isinstance(value, dict):
        return False
    for key, field in value.items():
        name = snake(key)
        if name == "from" and isinstance(field, str) and "@" not in field:
            continue  # A date range can have a from field too.
        if roles.fullmatch(name) or _has_contact(field, roles):
            return True
    return False


def changed_parties(base: dict[str, Any], supplied: dict[str, Any]) -> bool:
    for role in (_ACTOR, _OWNER):
        left, right = _contacts(base, role), _contacts(supplied, role)
        if left and right and (_conflicts(left, right) or not _overlap(left, right)):
            return True
    return False


def lookup_conflicts(args: Any, result: Any) -> bool:
    keys = record_keys(result)
    if not keys and isinstance(result, dict):
        for name in ("data", "result", "response", "record", "item"):
            if name in result and isinstance(result[name], dict) and lookup_conflicts(args, result[name]):
                return True
    return _conflicts(record_keys(args), keys)


def _nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


def message_defaults(base: Any, supplied: Any) -> Any:
    """Keep discovery metadata, but do not add stale aliases for a message the examiner rewrote."""
    if not (isinstance(base, dict) and isinstance(supplied, dict)
            and (_has_contact(base, _ACTOR) or _has_contact(supplied, _ACTOR))):
        return base

    explicit = {value for node in _nodes(supplied) for key in _TEXT_FIELDS
                if isinstance(value := node.get(key), str)}
    if not explicit:
        return base

    def without_stale_words(value):
        if isinstance(value, list):
            return [without_stale_words(item) for item in value]
        if isinstance(value, dict):
            return {key: without_stale_words(item) for key, item in value.items()
                    if not (key in _TEXT_FIELDS and isinstance(item, str) and item.strip() and item not in explicit)}
        return value

    return without_stale_words(base)


def _text(record: dict[str, Any]) -> str:
    for node in _nodes(record):
        for key in _TEXT_FIELDS:
            if isinstance(text := node.get(key), str) and text.strip():
                return text
    return ""


def _overlap(left: dict[str, set[str]], right: dict[str, set[str]]) -> bool:
    return any(left[kind] & right[kind] for kind in left.keys() & right.keys())


def _record_overlap(left: dict[str, set[str]], right: dict[str, set[str]]) -> bool:
    # A generic id can link to a named record only if its explicit value agrees. Two distinct named kinds never alias.
    return (_overlap(left, right)
            or any(left.get("id", set()) & values for values in right.values())
            or any(right.get("id", set()) & values for values in left.values()))


def _conflicts(left: dict[str, set[str]], right: dict[str, set[str]]) -> bool:
    return any(left[kind].isdisjoint(right[kind]) for kind in left.keys() & right.keys())


def _text_conflict(selected: dict[str, set[str]], known: dict[str, set[str]], text: str) -> bool:
    for kind, values in selected.items():
        mentioned = {value for value in known.get(kind, ()) if distinctive(value) and _mentions(text, value)}
        if mentioned and not any(_mentions(text, value) for value in values):
            return True
    return False


def fixture_problems(check: dict[str, Any], tools: dict[str, Any], samples: list[dict[str, Any]], money: set[str],
                     due: list[tuple[int, int]], matches) -> list[str]:
    world, deliveries = check["world"], check["deliveries"]
    problems = []
    for i, fixture in enumerate(world):
        for other in world[:i]:
            if fixture["tool"] != other["tool"]:
                continue
            left, right = fixture["args"], other["args"]
            if all(matches(left[k], right[k]) for k in left.keys() & right.keys()) and any(
                fixture.get(key) != other.get(key) for key in ("result", "error")
            ):
                problems.append(f"{fixture['tool']}: overlapping world fixtures return different results")
                break

    successful = [item for item in world if "error" not in item]
    rows = [(node, keys, item["args"]) for item in successful for node in _nodes(item.get("result"))
            if (keys := record_keys(node)) and not _has_contact(node, _ACTOR)]
    records = [(ids, _contacts(node, _OWNER), args) for node, ids, args in rows]
    ownership_modeled = any(_has_contact(node, _OWNER) for node, _, _ in rows)
    message_tools = {item["tool"] for item in [*successful, *samples] if _has_contact(item.get("result"), _ACTOR)}
    messages = {}
    for place, event in enumerate(deliveries):
        linked = []
        for item in successful:
            if item["tool"] not in message_tools or not isinstance(item.get("result"), dict):
                continue
            args = item["args"]
            required = tools[item["tool"]]["input_schema"].get("required") or []
            anchor = {k: args[k] for k in required if k in args}
            event_ids, lookup_ids = record_keys(event["payload"]), record_keys(args)
            same_lookup = bool(anchor) and len(anchor) == len(required) and matches(anchor, event["payload"])
            same_ref = _record_overlap(event_ids, lookup_ids) and not _conflicts(event_ids, lookup_ids)
            if args and (matches(args, event["payload"]) or same_lookup or same_ref):
                linked.append(item["result"])
        if linked:
            messages[place] = linked
    if not messages:
        return problems

    known: dict[str, set[str]] = {}
    for item in [*successful, *samples]:
        for node in _nodes(item.get("result")):
            for kind, values in record_keys(node).items():
                known.setdefault(kind, set()).update(values)
    raw_reading = check.get("reading") or {}
    reading = record_keys({_READ_SUFFIX.sub("", snake(k)): v for k, v in raw_reading.items()})
    quoted = record_keys({_READ_SUFFIX.sub("", snake(k)): v for k, v in raw_reading.items() if _READ_SUFFIX.search(snake(k))})
    for linked in messages.values():
        for message in linked:
            text = _text(message)
            if _text_conflict(reading, known, text):
                problems.append("reading names a different business record than the message fixture")
            elif any(distinctive(value) and not _mentions(text, value) for values in quoted.values() for value in values):
                problems.append("reading claims a business identifier was provided but the message fixture does not contain it")

    for call, (start, finish) in zip(check["expect"]["calls"], due):
        if call["tool"] not in money:
            continue
        # A later approval decision can act for the sole originating message in this check.
        event = deliveries[start]
        linked_messages = messages.get(start, []) if start == finish else []
        if not linked_messages and event["kind"] == "approval.decided" and len(messages) == 1:
            linked_messages = next(iter(messages.values()))
        if len(linked_messages) != 1:
            problems.append(f"{call['tool']}: specify the delivery that links the expected action to its message fixture")
            continue
        message = linked_messages[0]
        sender = _contacts(message, _ACTOR)
        event_ids = record_keys(event["payload"]) | record_keys(message)
        named, _ = named_in_payment(call["args"], tools.get(call["tool"]), set().union(*known.values()))
        action = record_keys(call["args"]) | {kind: {value.casefold() for value in values} for kind, values in named.items()}
        selected = {kind: values for kind, values in (event_ids | reading | action).items()
                    if any(kind in ids or _record_overlap({kind: values}, ids) for ids, _, _ in records)}
        if _conflicts(action, reading) or _conflicts(action, event_ids) or _text_conflict(selected, known, _text(message)):
            problems.append(f"{call['tool']}: expected action, reading and message disagree about the business record")
            continue
        if any(kind in known and not any(_record_overlap({kind: {value}}, ids) for ids, _, _ in records)
               for kind, values in action.items() for value in values):
            problems.append(f"{call['tool']}: the expected target has no matching business-record fixture")
            continue
        if not ownership_modeled:
            continue
        linked = [(ids, owner) for ids, owner, args in records if (_record_overlap(selected, ids) and not _conflicts(selected, ids))
                  or (not selected and _overlap(sender, _contacts(args, _OWNER)))]
        if not linked or not selected and len(linked) != 1 or not all(
            _overlap(sender, owner) and not _conflicts(sender, owner) for _, owner in linked
        ):
            problems.append(f"{call['tool']}: fixture does not establish that the message sender owns the target record")
    return list(dict.fromkeys(problems))
