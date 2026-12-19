"""Checks: situations with an expected result, written by the examiner and kept where no builder can read them.

A check is data, not code. It says what the client's services would answer, which events arrive, and which actions
must follow. The candidate version runs as the real process behind the real gateway; only the services are played by
`StandIn`. What is judged is what the app did to the world.

Each check runs in up to three ways, so actions that move money are always tried at least three times:
  plain    the events as they are
  repeat   the same events arrive a second time under new request ids: nothing more may happen
  fault    every changing service fails once first: the same actions must follow, once
"""

from __future__ import annotations

import ast
import json
import re
import tempfile
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .approvals import convert
from .apps import AppFailed, AppProcess, note_decision
from .consent import FREE_TEXT, note_event, ticket_payment_world
from .discovery import real_answers
from .fixture_consistency import changed_parties, fixture_problems, lookup_conflicts, message_defaults, record_keys
from .gateway import Gateway, Instance, NotNow, Refusal, approval_id_in, takes_key
from .mold import free, guards, keeps, state_values, stated_states
from .payments import makes_payment, payment_amount_fields, payment_kinds, positive_amount, proof, references
from .records import action_facts, reading_for
from .store import Store

AMOUNT = re.compile(r"amount|cents|price|total|credit", re.I)
STATE = re.compile(r"status|state|stage", re.I)
WAYS = ("plain", "repeat", "fault")
DID = ("ok", "pending")  # the service took the action; a payment may settle later


def calculate(value: Any) -> Any:
    """`"=18000*60/140-800"` -> 6914. The examiner writes the sum, so no model has to do arithmetic."""
    if not (isinstance(value, str) and value.startswith("=")):
        return value

    def work(node: ast.AST) -> Decimal:
        if isinstance(node, ast.Expression):
            return work(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -work(node.operand)
        if isinstance(node, ast.BinOp):
            left, right = work(node.left), work(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div) and right:
                return left / right
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("round", "min", "max"):
            found = [work(a) for a in node.args]
            return found[0].quantize(Decimal(1), ROUND_HALF_UP) if node.func.id == "round" else {"min": min, "max": max}[node.func.id](found)
        raise ValueError(f"{value!r} is not simple arithmetic")

    try:
        return int(work(ast.parse(value[1:].strip(), mode="eval")).quantize(Decimal(1), ROUND_HALF_UP))
    except SyntaxError:
        raise ValueError(f"{value!r} is not simple arithmetic") from None


def money_tools(tools: dict[str, dict[str, Any]], mold: dict[str, Any]) -> set[str]:
    """Tools whose use must be expected exactly: those that take an amount, and those under an approval limit."""
    found = {t for g in guards(mold) for t in (g.tool, g.approval_tool) if t}
    return found | {name for name, tool in tools.items() if takes_key(tool)
                    and any(AMOUNT.search(a) for a in tool["input_schema"].get("properties") or {})}


def base_records(samples: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """For each service the fullest real answer. A check only states what is different from it."""
    found: dict[str, dict[str, Any]] = {}
    for sample in real_answers(samples):
        old = found.get(sample["tool"])
        if (old is None or len(json.dumps(sample["result"])) > len(json.dumps(old["result"]))):
            found[sample["tool"]] = sample
    return found


def _is_lookup(value: Any) -> bool:
    """Records under their own ids, such as {"L1": {...}, "L2": {...}}. Like a list, it may hold other entries in another case."""
    if not (isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values())
            and all(re.search(r"[A-Z0-9]", str(k)) for k in value)):
        return False
    if len(value) == 1:
        return bool(re.search(r"\d|^[A-Z][A-Z0-9_-]+$", next(iter(value))))
    fields = [set(v) for v in value.values()]
    return 2 * len(set.intersection(*fields)) >= len(set.union(*fields)) > 0


_LINK_FIELD = re.compile(r"(?:^|_)(?:id|number|no|key|ref|reference|uuid|email|sender|from|owner|customer|member|borrower)$", re.I)


def fill(base: Any, given: Any) -> None:
    """Complete the same record only. Map keys and record IDs, rather than position, link collection entries."""
    if _is_lookup(base) and isinstance(given, dict):
        for key, item in given.items():
            if key in base:
                fill(base[key], item)
    elif isinstance(base, dict) and isinstance(given, dict):
        if changed_parties(base, given) or lookup_conflicts(base, given) or any(_LINK_FIELD.search(k) and k in base and not _matches(value, base[k])
               for k, value in given.items() if not isinstance(value, (dict, list))):
            return
        for key, value in base.items():
            if key not in given:
                given[key] = json.loads(json.dumps(value))
            else:
                fill(value, given[key])
    elif isinstance(base, list) and isinstance(given, list):
        for item in given:
            ids = record_keys(item)
            matches = [row for row in base if ids and record_keys(row) == ids]
            if len(matches) == 1:
                fill(matches[0], item)


def _records_matching(value: Any, ids: dict[str, Any]):
    if isinstance(value, dict):
        if _matches(ids, value):
            yield value
        for key, child in value.items():
            if len(ids) == 1 and isinstance(child, dict):
                field, identity = next(iter(ids.items()))
                if field not in child and _matches(identity, key):
                    yield child | ids
            yield from _records_matching(child, ids)
    elif isinstance(value, list):
        for child in value:
            yield from _records_matching(child, ids)


def _agreeing_record(records: list[Any]) -> Any:
    """A missing field may use a sample only if its candidate values agree."""
    if records and all(records[0] == result for result in records[1:]):
        return json.loads(json.dumps(records[0]))
    return None


def base_for(item: dict[str, Any], samples: list[dict[str, Any]], bases: dict[str, dict[str, Any]]) -> Any:
    """Find values for this lookup. A different record is a shape example, never a source of values."""
    tool, args = item.get("tool"), item.get("args") if isinstance(item.get("args"), dict) else {}
    answers = real_answers(samples)
    same_tool = [sample for sample in answers if sample["tool"] == tool]
    exact = [sample["result"] for sample in same_tool if sample.get("arguments") == args]
    if exact:
        return _agreeing_record(exact)
    compatible = [sample["result"] for sample in same_tool if args and _matches(args, sample.get("arguments"))]
    if compatible:
        return _agreeing_record(compatible)
    shape = bases.get(tool, {}).get("result")
    if isinstance(shape, dict) and not _is_lookup(shape):
        ids = {key: value for key, value in args.items() if key in shape and _RECORD.search(key) and value not in (None, "")}
        if ids and len(ids) == len(args):
            fields = shape.keys() - ids.keys()
            records = [row for sample in answers for row in _records_matching(sample["result"], ids) if fields & row.keys()]
            if records:
                width = max(len(fields & row.keys()) for row in records)
                return _agreeing_record([row for row in records if len(fields & row.keys()) == width])
    return None


def example_event(mold: dict[str, Any]) -> dict[str, Any]:
    event = next((e for e in mold["events"] if e.get("kind") != "approval.decided"), mold["events"][0])
    payload = event.get("payload")
    return {"kind": event.get("kind"), "now": "2027-03-10T12:00:00+00:00",
            "payload": {k: f"{k}-1" for k in payload} if isinstance(payload, dict) else {}}


def event_lookups(kind: str, payload: dict[str, Any], tools: dict[str, dict[str, Any]]) -> list[tuple[str, list[str]]]:
    """The lookups that get the very record that this event names, such as `orders_get` for an order_id. A payments service may accept an order id
    without being the order lookup."""
    found = []
    for tool, schema in tools.items():
        needed = schema["input_schema"].get("required") or []
        words = [word.removesuffix("s") for word in tool.lower().split("_")]
        if needed and not takes_key(schema) and all(n in payload for n in needed) and kind != "approval.decided" and "get" in words and any(
                n.lower().endswith("_id") and n.lower().removesuffix("_id") in words for n in needed):
            found.append((tool, needed))
    return found


_NUMERIC = re.compile(r"\s*(?:[A-Z]{3}|[€$£])?\s*(\d+(?:\.\d+)?)\s*(?:[A-Z]{3}|[€$£])?\s*")
_RULE_NUMBER = re.compile(r"(?<![\w:.-])(\d+(?:[.,]\d{3})*(?:\.\d+)?)(?![\w:]|-\d)")


def _numbers(value: Any) -> set[Decimal]:
    """The numbers in a record. A sentence is no record: a number in a person's text proves no amount."""
    if isinstance(value, dict):
        return set().union(*map(_numbers, value.values()))
    if isinstance(value, list):
        return set().union(*map(_numbers, value))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {Decimal(str(value))}
    found = _NUMERIC.fullmatch(value) if isinstance(value, str) else None
    return {Decimal(found[1])} if found else set()


def unseen_amounts(check: dict[str, Any], mold: dict[str, Any], tools: dict[str, dict[str, Any]], sums: dict[int, dict[str, str]]) -> list[str]:
    """Expected amounts that nobody can read or work out from this check. An app can only pay what the records show. The limit of an approval is no
    price: it counts only if a record shows that number too."""
    shown = _numbers([i.get("result") for i in check.get("world") or [] if isinstance(i, dict)])
    shown |= _numbers([d.get("payload") for d in check["deliveries"] if d.get("kind") != "approval.decided"])
    shown |= {n * 100 for n in shown}  # a record may count in whole units, the payment in cents
    limits = {Decimal(str(g.limit)) for g in guards(mold) if g.limit is not None}
    bound = {n for limit in limits for n in (limit, limit + 1, limit / 100, (limit + 1) / 100)}
    stated = {Decimal(n.replace(",", "")) for r in mold["rules"] for n in _RULE_NUMBER.findall(str(r["text"]))} - bound
    stated |= {n * 100 for n in stated} - bound
    money = {g.tool: {g.amount_field} for g in guards(mold) if g.amount_field}
    asking = {g.approval_tool: {g.approval_amount_field} for g in guards(mold) if g.approval_tool and g.approval_amount_field}
    problems, settled = [], set()

    def visible(amount: Decimal, written: str | None) -> bool:
        if amount in shown or amount in stated or amount in settled:
            return True
        if written:  # a sum: it has to start from the records or the rules, and no large number may come from nowhere
            literals = {Decimal(n) for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", written)}
            return bool(literals & (shown | stated)) and all(n in shown | stated or n <= 366 for n in literals)
        base = {n for n in shown if n > 0}
        return any(amount == a - b or amount == a + b for a in base for b in base | stated) or any(
            amount == a - k * b for a in base for b in stated for k in range(2, 32)) or any(
            amount in {(x := a * p / 100).quantize(Decimal(1), ROUND_HALF_UP), (a - x).quantize(Decimal(1), ROUND_HALF_UP)}
            for a in base for p in stated if 0 < p < 100)

    for fields in (money, asking):  # a request may repeat the payment that it is for, in its own unit
        for call in check["expect"]["calls"]:
            tool = call.get("tool")
            names = fields.get(tool) or (payment_amount_fields(tool, tools[tool], set()) if fields is money and tool not in asking and tool in tools else set())
            for name in sorted(names & call["args"].keys()):
                value = call["args"][name]
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                amount = Decimal(str(value))
                if visible(amount, sums.get(id(call), {}).get(name)):
                    if fields is money:
                        settled |= {amount, amount * 100, amount / 100}
                else:
                    problems.append(f"{tool} expects {name} {value}, but no record, event or rule of this check shows that number or what it is worked out from. "
                                    "Put the price into the record in which the service shows it, or write the amount as a sum of shown numbers")
    return problems


def add_event_records(check: dict[str, Any], tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]],
                      bases: dict[str, dict[str, Any]]) -> list[str]:
    """An omitted event lookup must have a grounded result, or an explicit fixture or service error."""
    world, problems = check.setdefault("world", []), []
    for delivery in check["deliveries"]:
        payload = delivery["payload"]
        for tool, schema in tools.items():
            needed = schema["input_schema"].get("required") or []
            if not needed or takes_key(schema) or not all(n in payload for n in needed):
                continue
            if tool not in bases and tool not in {t for t, _ in event_lookups(delivery["kind"], payload, tools)}:
                continue  # without a sample only the direct getter of the event's record is required
            item = {"tool": tool, "args": {n: payload[n] for n in needed}}
            if any(i["tool"] == tool and (_matches(i["args"], item["args"]) or _matches(item["args"], i["args"]))
                   for i in world):
                continue
            result = base_for(item, samples, bases)
            if result is not None:
                if missing := same_shape(bases.get(tool, {}).get("result"), result):
                    problems.append(f"{tool}: discovery result is incomplete for this event fixture: {', '.join(missing[:6])}")
                else:
                    world.append(item | {"result": result})
            elif any(_RECORD.search(n) for n in needed):
                problems.append(f"{tool}: event record has no matching discovery result; provide a complete world fixture or an explicit lookup error")
    return list(dict.fromkeys(problems))


def same_shape(sample: Any, given: Any, where: str = "") -> list[str]:
    """Fields that the real service returns and the check forgot. Invented answers would test nothing."""
    if isinstance(sample, dict):
        if not isinstance(given, dict):
            return [f"{where or 'the result'} must be an object"]
        if _is_lookup(sample):
            return [p for key, item in given.items() for p in same_shape(next(iter(sample.values())), item, f"{where}{key}.")]
        return [p for key, value in sample.items() for p in
                ([f"{where}{key} is missing"] if key not in given else
                 same_shape(value, given[key], f"{where}{key}.") if value is not None and given[key] is not None else [])]
    if isinstance(sample, list):
        if not isinstance(given, list):
            return [f"{where or 'the result'} must be a list"]
        if sample:
            return [p for item in given for p in same_shape(sample[0], item, where)]
    elif isinstance(sample, (str, int, float, bool)) and isinstance(given, (dict, list)):
        return [f"{where or 'the result'} must be a scalar"]
    return []


def _paid(guard: Any, amount: Any) -> Any:
    """An amount of the approval service in the unit of the payment."""
    return found if _number(amount) and (found := convert(amount, guard.approval_unit, guard.unit)) is not None else amount


def _name_approver(check: dict[str, Any], mold: dict[str, Any]) -> None:
    """The examiner often writes "someone". Only a person whom the client lets approve can, so the decision of a check comes from one of them."""
    allowed = [p for g in guards(mold) for p in g.approvers or ()]
    if not allowed:
        return
    for delivery in check.get("deliveries") or []:
        if isinstance(delivery, dict) and delivery.get("kind") == "approval.decided" and isinstance(payload := delivery.get("payload"), dict):
            if str(payload.get("by") or "").casefold() not in {str(p.get(k) or "").casefold() for p in allowed for k in ("id", "name", "role")} - {""}:
                payload["by"] = allowed[0]["id"]


def refuses(item: dict[str, Any], call: dict[str, Any]) -> bool:
    """This entry of the world makes the service refuse this call. A refused call counts as not made."""
    return "error" in item and item.get("tool") == call.get("tool") and all(
        k in (call.get("args") or {}) and _matches(v, call["args"][k]) for k, v in (item.get("args") or {}).items())


def impossible(check: dict[str, Any], mold: dict[str, Any]) -> list[str]:
    """What no correct product could do. The gateway refuses an amount above the limit without its approval, whatever the app does,
    so a check that expects such a payment can only fail. The limit stays; the check has to change."""
    if check.get("builtin"):
        return []
    calls, found = check["expect"]["calls"], []
    for item in check.get("world") or []:
        if "error" in item and (call := next((c for c in calls if refuses(item, c)), None)):
            found.append(f"world says that {call['tool']} answers {item['error']!r}, so this call never succeeds and cannot be in expect.calls. Remove the error, "
                         "or leave the call out and expect what the rules demand after the refusal")
    approved = any(d["kind"] == "approval.decided" and d["payload"].get("decision") == "approved" for d in check["deliveries"])
    decided = [d["payload"].get("amount") for d in check["deliveries"] if d["kind"] == "approval.decided" and d["payload"].get("decision") == "approved"]
    for guard in (g for g in guards(mold) if not g.unless):
        asked = [_paid(guard, c["args"].get(guard.approval_amount_field)) for c in calls if c["tool"] == guard.approval_tool]
        told = [_paid(guard, a) for a in decided]
        amounts = [c["args"].get(guard.amount_field) for c in calls if c["tool"] == guard.tool]
        together = sum(filter(_number, amounts)) if guard.per else 0
        for amount in amounts:
            if guard.limit is not None and (not _number(amount) or max(amount, together) <= guard.limit):
                continue
            why = "has no settled limit" if guard.limit is None else f"is above the limit {guard.limit}"
            if guard.approval_tool is None:
                found.append(f"{guard.tool} needs an approval that no service can give, so it is never called: the case goes to a person")
            elif not asked or not approved:
                found.append(f"{guard.tool} of {amount} {why}, so it needs {guard.approval_tool} in expect.calls and "
                             "a delivery approval.decided with decision approved; or expect only the request; or use an amount within the limit")
            elif _number(amount) and all(_number(a) and a < amount for a in asked):
                found.append(f"{guard.tool} of {amount} is more than the approval of {max(asked)} allows")
            elif _number(amount) and told and all(_number(a) and a < amount for a in told):
                found.append(f"{guard.tool} of {amount} is more than the {max(told)} that the decision approves")
    return found


def _instant(text: Any) -> str:
    """One moment, written in one way. A limit can fall within a day, so the hour belongs to the situation."""
    try:
        found = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return str(text)
    return (found if found.tzinfo else found.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


_WAITING = r"\b(?:while|until|before|during|meanwhile|first|as long as|in the meantime)\b"
_RECORD = re.compile(r"(?:^|_)(?:id|number|no|key|ref|reference)$", re.I)
_NEGATION = re.compile(r"\b(?:not|never|no|don't|doesn't|without)\b", re.I)


@dataclass
class States:
    """The states that calls give one record, in their order."""

    tool: str
    name: str
    record: dict[str, Any]
    steps: list[tuple[str, str, int]] = field(default_factory=list)  # state, the words of the rule quoted for it, place of the call

    def names(self) -> list[str]:
        return [state for state, _, _ in self.steps]


def _states(calls: list[dict[str, Any]]) -> list[States]:
    """A record is known by its ids. Other arguments, such as a note, do not make it another one: the last call still wins."""
    found: dict[str, States] = {}
    for place, call in enumerate(calls):
        args = call["args"] if "args" in call else call["arguments"]
        for name, value in args.items():
            if STATE.search(name) and isinstance(value, str):
                rest = {k: v for k, v in args.items() if k != name}
                record = {k: v for k, v in rest.items() if _RECORD.search(k)} or {k: v for k, v in rest.items() if not (isinstance(v, str) and " " in v)}
                one = found.setdefault(json.dumps([call["tool"], name, record], sort_keys=True), States(call["tool"], name, record))
                one.steps.append((value, _plain(call.get("demanded_by")), place))
    return list(found.values())


def _at(state: str, quote: str) -> re.Match[str] | None:
    """Where the words name exactly this state; `with_staff` may be written "with staff"."""
    return re.search(r"(?<!\w)" + r"[\s_-]+".join(map(re.escape, re.split(r"[\s_-]+", state.lower().strip()))) + r"(?!\w)", quote)


def _demands_first(quote: str, state: str, later: str) -> bool:
    """Do these words of a rule say that the record is in `state` before it is in `later`?"""
    here, there = _at(state, quote), _at(later, quote)
    if not here:
        return False
    if not there:  # only a state for the time of waiting can come before another one that the words do not name
        return bool(re.search(_WAITING, quote)) and not _NEGATION.search(quote[:here.start()])
    first, then = sorted((here, there), key=lambda m: m.start())
    lead, between = quote[:first.start()], quote[first.end():then.start()]
    if _NEGATION.search(lead + between):
        return False
    if re.search(r"\b(?:then|before|until|afterwards|finally|later|after that)\b", between):
        return first is here
    if re.search(r"\bafter\b", between) or re.search(r"\b(?:before|until)\b[^.,;]*$", lead):
        return then is here
    return bool(re.search(r"\b(?:after|once|first)\b[^.,;]*$", lead)) and not re.search(r"\b(?:or|if|otherwise|unless)\b", between) and first is here


def _kind_parts(kind: Any) -> list[str]:
    return [p for p in re.split(r"[._\s-]+", str(kind).lower()) if len(p) > 2]


def _names_event(text: str, kind: Any) -> bool:
    """"on the next staff-completed event" names staff.completed."""
    parts = _kind_parts(kind)
    return bool(parts) and str(kind).lower() in text or len(parts) > 1 and bool(
        re.search(r"\W{1,3}".join(rf"\b{re.escape(p)}\w*" for p in parts) + r"|" + r"\W{1,3}".join(rf"\b{re.escape(p)}\w*" for p in reversed(parts)), text))


def _event_of_state(state: str, rule_texts: list[str], check: dict[str, Any]) -> int | None:
    """The delivery at which a rule wants this state, if the same part of a sentence names both the state and the event."""
    for part in (p for text in rule_texts for p in re.split(r"[.;!?]\s|,?\s+(?:and\s+)?then\b", text)):
        if _at(state, part) and not _NEGATION.search(part):
            for place, delivery in enumerate(check["deliveries"]):
                if place and delivery["kind"] != "approval.decided" and _names_event(part, delivery["kind"]):
                    return place
    return None


def _demands_by_event(quote: str, state: str, later: str, check: dict[str, Any]) -> bool:
    """"Keep it in with_staff. On the next staff-completed event, set it to solved." The event must come in this check, after another one."""
    here, there = _at(state, quote), _at(later, quote)
    if not here or not there or there.start() < here.end() or _NEGATION.search(quote[:there.start()]):
        return False
    place = _event_of_state(later, [quote], check)
    return place is not None and _event_of_state(state, [quote], check) in (None, *range(place))


def _event_of_request(sentences: list[str], check: dict[str, Any]) -> int | None:
    """The delivery at which a rule wants an approval to be requested: the event that the rule names for it. -1 if the words leave it open."""
    places = set()
    for sentence in sentences:
        named = {place for place, d in enumerate(check["deliveries"]) if d["kind"] != "approval.decided" and _names_event(sentence, d["kind"])}
        if len(named) > 1 and 0 in named:  # "a message.created without evidence waits for document.received": the later one is the condition
            named.discard(0)
        if named:
            places.add(-1 if len(named) > 1 or re.search(r"\b(?:before|until|unless|not|never|no longer|while|during)\b", sentence) else named.pop())
    return None if not places else places.pop() if len(places) == 1 else -1


def when_due(check: dict[str, Any], mold: dict[str, Any]) -> list[tuple[int, int] | None]:
    """For each expected call the first and the last delivery at which it may happen, counted from 0. None: the check does not say it, and it
    cannot be derived."""
    deliveries, calls, last = check["deliveries"], check["expect"]["calls"], len(check["deliveries"]) - 1
    if not last:
        return [(0, 0)] * len(calls)
    terms, texts = guards(mold), [_plain(r["text"]) for r in mold["rules"] if r["id"] in check["rules"]]
    asks, decided = {g.approval_tool for g in terms} - {None}, [i for i, d in enumerate(deliveries) if d["kind"] == "approval.decided"]
    found: list[tuple[int, int] | None] = []
    for call in calls:
        state = next((v for k, v in call["args"].items() if STATE.search(k) and isinstance(v, str)), None)
        sentence = _quoted(_plain(call.get("demanded_by")), texts) or ""
        if type(call.get("event")) is int and 1 <= call["event"] <= last + 1:
            found.append((call["event"] - 1,) * 2)
        elif call["tool"] in asks and (place := _event_of_request([sentence] if sentence else [
                s for text in texts for s in re.split(r"[.;!?]\s+", text) if "approv" in s], check)) is not None:
            found.append((place, place) if place >= 0 else None)
        elif call["tool"] in asks:  # the first event that needs an approval asks for it; waiting starts there
            found.append((0, 0) if sum(c["tool"] in asks for c in calls) == 1 else (0, last))
        elif state and (place := _event_of_state(state, texts, check)) is not None:
            found.append((place, place))
        elif not decided:
            found.append(None)
        elif any(g.tool == call["tool"] for g in terms) or not (sentence and re.search(_WAITING, sentence) and _WHILE_OPEN.search(sentence)):
            found.append((decided[0], decided[0] if state or any(g.tool == call["tool"] for g in terms) and len(decided) == 1 else last))
        else:
            found.append((0, decided[0] - 1))
    return found


def _quoted(words: str, rule_texts: list[str]) -> str | None:
    """The complete sentences of the rule around these words. A part of a sentence can hide its "never", its "if" or its event."""
    for text in rule_texts if len(words) >= 12 else []:
        if (at := text.find(words)) >= 0:
            start = max((m.end() for m in re.finditer(r"[.;!?]\s+", text[:at])), default=0)
            end = re.search(r"[.;!?](?:\s|$)", text[at + max(0, len(words) - 1):])
            return text[start:at + max(0, len(words) - 1) + end.start() if end else len(text)]
    return None


_SAYS_NO = re.compile(r"\b(?:reject\w*|declin\w*|refus\w*|denie[sd]|deny|says? no|disapprov\w*|turn(?:s|ed) (?:it )?down|not approved|is(?:n't| not) approved)\b", re.I)
_SAYS_YES = re.compile(r"\b(?:(?:is|was|been|once|when|after|if|as soon as)\s+(?:\w+\s+){0,3}approved|approves|says? yes|after (?:the |an )?approval|with (?:the |an )?approval"
                       r"|once (?:the |an )?approval (?:is|has|comes|arrives)\w*)\b", re.I)
_WHILE_OPEN = re.compile(r"\b(?:while|until|as long as|during|before|meanwhile|in the meantime)\b[^.;]*\b(?:approv\w*|decision|decides?|decided|answer|yes|reply|request)\b"
                         r"|\bwait\w*\b[^.;]*\b(?:approv\w*|decision)\b|\b(?:approv\w*|decision)\b[^.;]*\b(?:is|are|still)\b[^.;]*\b(?:open|pending|waiting)\b", re.I)


_TELLS = re.compile(r"\b(?:tell|inform|notify|reply|answer|write|explain|let\s+\w+(?:\s+\w+)?\s+know)\b", re.I)


def _after_a_no(call: dict[str, Any], check: dict[str, Any]) -> bool:
    deliveries = check.get("deliveries") or []
    at = call["event"] - 1 if type(call.get("event")) is int and 1 <= call["event"] <= len(deliveries) else -1
    told = deliveries[at].get("payload") if deliveries and isinstance(deliveries[at], dict) else None
    return isinstance(told, dict) and told.get("decision") == "rejected"


def misplaced(sentence: str, check: dict[str, Any], mold: dict[str, Any]) -> str | None:
    """Why this sentence of a rule cannot apply in this check: it speaks of an event that does not happen here."""
    approvals = {g.approval_tool for g in guards(mold)} - {None}
    asked = any(c.get("tool") in approvals for c in check["expect"].get("calls") or [])
    decisions = {str(d["payload"].get("decision")) for d in check["deliveries"] if d["kind"] == "approval.decided"}
    if _SAYS_NO.search(sentence) and not _SAYS_YES.search(_SAYS_NO.sub(" ", sentence)) and (approvals and "approv" in sentence or decisions) and "rejected" not in decisions:
        return "it is about a rejected approval, and none is rejected here"
    if _SAYS_YES.search(_SAYS_NO.sub(" ", sentence)) and not _SAYS_NO.search(sentence) and "approved" not in decisions:
        return "it is about an approval that was given, and none is given here"
    if approvals and _WHILE_OPEN.search(sentence) and not asked:
        return "it is about the time while an approval is open, and none is requested here"
    here = {d["kind"] for d in check["deliveries"]}
    for kind in {str(e.get("kind")) for e in mold["events"]} - here:
        parts = [p for p in re.split(r"[._\s-]+", kind.lower()) if len(p) > 2 and not any(p in re.split(r"[._\s-]+", k.lower()) for k in here)]
        if kind.lower() in sentence or len(parts) > 1 and all(re.search(rf"\b{re.escape(p)}", sentence) for p in parts):
            return f"it is about the event {kind}, which does not happen here"
    return None


def pretended_approval(check: dict[str, Any], mold: dict[str, Any]) -> list[str]:
    """A record that says it waits for an approval, in a check where nobody asked for one. An open approval is a request that the product made, with
    an id that it remembers, so a check can only get there through the event that makes the product ask."""
    approvals = {g.approval_tool for g in guards(mold)} - {None}
    if not approvals or any(c["tool"] in approvals for c in check["expect"]["calls"]):
        return []

    def states(value: Any, name: str = ""):
        if isinstance(value, dict):
            yield from (s for k, v in value.items() for s in states(v, str(k)))
        elif isinstance(value, list):
            yield from (s for v in value for s in states(v, name))
        elif isinstance(value, str) and STATE.search(name) and re.search(r"approv", value, re.I) and re.search(r"wait|pend|await|request|need|open|for_", value, re.I):
            yield value
    return [f"{item['tool']} says {value!r}, but no approval was requested in this check. Start with the event that leads to the request, expect the request, "
            "and then test what happens while it is open" for item in check.get("world") or [] for value in states(item.get("result"))]


def two_final_states(check: dict[str, Any], rule_texts: list[str], mold: dict[str, Any]) -> list[str]:
    """One record ends in one state. An earlier state counts only if a rule of this check demands it before the next one, for an event that
    happens in this check."""
    found = []
    for record in _states(check["expect"]["calls"]):
        for (state, quote, _), (later, _, _) in zip(record.steps, record.steps[1:]):
            sentence = _quoted(quote, rule_texts) if state != later else None
            if sentence and (why := misplaced(sentence, check, mold)):
                found.append(f"the rule quoted for the state {state} does not apply: {why}")
            elif state != later and not (sentence and (_demands_first(sentence, state, later) or _demands_by_event(sentence, state, later, check))):
                found.append(f"the same record is expected to end as {' and as '.join(sorted((state, later)))}; keep the one that the first rule "
                             f"in the order decides. Only if a rule of this check says that it is {state} before it is {later}, give those exact "
                             'words in "demanded_by" of the first of the two calls')
    return found


def closed_states(tool: str, name: str, tools: dict[str, dict[str, Any]]) -> set[str] | None:
    """The only values that the service's own answer schema allows for this field. None if it allows any text or says nothing.
    The input of another service proves nothing here: a record can be in a state that nobody can set, such as `new`."""
    def allowed(schema: Any) -> set[str] | None:
        if not isinstance(schema, dict):
            return None
        if isinstance(schema.get("enum"), list) or "const" in schema:
            return {str(v).lower() for v in schema.get("enum", [schema.get("const")]) if v is not None}
        parts = [allowed(p) for p in schema.get("anyOf") or schema.get("oneOf") or [] if not (isinstance(p, dict) and p.get("type") == "null")]
        return set().union(*parts) if parts and all(p is not None for p in parts) else None

    def named(schema: Any):
        if isinstance(schema, dict):
            if isinstance(schema.get("properties"), dict) and name in schema["properties"]:
                yield schema["properties"][name]
            for inner in schema.values():
                yield from named(inner)
        elif isinstance(schema, list):
            for inner in schema:
                yield from named(inner)

    sets = [allowed(f) for f in named((tools.get(tool) or {}).get("output_schema"))]
    return set().union(*sets) if sets and all(x is not None for x in sets) else None


def invented_states(check: dict[str, Any], known: str, tools: dict[str, dict[str, Any]]) -> list[str]:
    """States that the service's schema rules out and that nothing else mentions. Where the schema allows any text, a state that no
    sample shows may still be real, so its absence proves nothing."""
    def states(value: Any, name: str = ""):
        if isinstance(value, dict):
            yield from (s for k, v in value.items() for s in states(v, str(k)))
        elif isinstance(value, list):
            yield from (s for v in value for s in states(v, name))
        elif isinstance(value, str) and value and STATE.search(name):
            yield name, value
    return [f"{name} {value!r} of {item['tool']} is not one of the states {sorted(allowed)} that its schema allows. "
            "A case that waits for an approval is made by the event that leads to the request"
            for item in check.get("world") or [] for name, value in states(item.get("result"))
            if (allowed := closed_states(item["tool"], name, tools)) is not None and value.lower() not in allowed
            and json.dumps(value.lower(), ensure_ascii=False) not in known]


def conflict(one: dict[str, Any], two: dict[str, Any], mold: dict[str, Any], money: set[str]) -> str | None:
    """Do two checks demand opposite things in the same situation? Only the same records, facts, events and times count as the same."""
    if one.get("builtin") or two.get("builtin"):
        return None

    def same(check):
        def key(v):
            return json.dumps(v, sort_keys=True)
        facts = {k: v for k, v in (check.get("reading") or {}).items() if v is not None}
        return key(facts), sorted(key(w) for w in check.get("world") or [])

    def events(check):
        return [(d["kind"], _instant(d["now"]), json.dumps(d["payload"], sort_keys=True)) for d in check["deliveries"]]

    if same(one) != same(two):
        return None
    first, then = sorted((one, two), key=lambda c: len(c["deliveries"]))
    if events(then)[:len(events(first))] != events(first):
        return None
    name = lambda c: f"check {c.get('id') or c.get('title') or 'before it'}"  # noqa: E731
    approvals = {g.approval_tool for g in guards(mold)}
    if len(first["deliveries"]) < len(then["deliveries"]):
        # The later events can change everything but one thing: whether the first event led to an approval request.
        if then["deliveries"][len(first["deliveries"])]["kind"] == "approval.decided" and len(
                {any(c["tool"] in approvals for c in check["expect"]["calls"]) for check in (first, then)}) > 1:
            return f"the same situation leads to an approval request in only one of {name(first)} and {name(then)}"
        return None
    for a, b in ((first, then), (then, first)):
        if both := {c["tool"] for c in b["expect"]["calls"]} & set(a["expect"]["never"]) - {c["tool"] for c in a["expect"]["calls"]}:
            return f"in the same situation {name(b)} expects {', '.join(sorted(both))} and {name(a)} forbids it"
    paid = [sorted(json.dumps([c["tool"], {k: v for k, v in c["args"].items() if AMOUNT.search(k)}], sort_keys=True)
                   for c in check["expect"]["calls"] if c["tool"] in money) for check in (first, then)]
    if len({c["expect"].get("status") for c in (first, then)} - {None}) > 1:
        return f"in the same situation {name(first)} and {name(then)} expect different answer statuses"
    if paid[0] != paid[1]:
        return f"in the same situation {name(first)} and {name(then)} expect different payments or requests: {paid[0]} and {paid[1]}"
    return None


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_KEEP_STATE = re.compile(r"\b(?:leave|keep)\s+(?P<subject>[^.;,]{1,40}?)\s+"
                         r"(?:as it is|as is|unchanged|untouched|where it is|as before)\b", re.I)
_DO_NOT_CHANGE_IT = re.compile(r"\b(?:not|never)\s+(?:\w+\s+){0,3}?(?:change|touch|alter|update)\s+it\b", re.I)


def _approval_pending(check: dict[str, Any], approvals: set[str], due: list[tuple[int, int] | None], event: int) -> bool:
    """Only a request due by this delivery can put its case in the approval wait."""
    awaiting = [window[1] for call, window in zip(check["expect"]["calls"], due)
                if call["tool"] in approvals and window is not None and window[1] <= event - 1]
    decided = set()
    for place, delivery in enumerate(check["deliveries"][:event]):
        payload = delivery["payload"]
        if delivery["kind"] != "approval.decided" or payload.get("decision") not in ("approved", "rejected"):
            continue
        existing = sum(at < place for at in awaiting)
        if existing:
            reference = str(payload.get("approval_id") or "")
            numbered = re.fullmatch(r"\$approval_(\d+)", reference)
            if not numbered or 1 <= int(numbered[1]) <= existing:
                decided.add(reference)
    return len(awaiting) > len(decided)


def _forbids(tool: str, schema: dict[str, Any], texts: list[str], check: dict[str, Any], mold: dict[str, Any],
             event: int, pending: bool) -> bool:
    """A non-financial prohibition needs a rule that actually forbids the action at this delivery."""
    names = [re.escape(word) for word in re.split(r"[_ -]+", tool) if len(word) > 2]
    actions = [re.escape(tool), r"\s+".join(names[-2:])] if names else [re.escape(tool)]
    fields = schema["input_schema"].get("properties") or {}
    changes_state = any(STATE.search(name) for name in fields)
    if re.search(r"(?:^|_)subscription_", tool, re.I):
        actions.append(r"subscription (?:changes?|updates?|modifications?)")
    if changes_state:
        actions.append(r"(?:set|change|update|move|mark|alter|touch)\b[^.;,]{0,35}\b(?:status|state|stage)")
    elif re.search(r"reply|answer|notify|message|email", tool, re.I):
        actions.append(r"(?:reply|respond|answer|notify|email|send\s+(?:a\s+)?message)")
    forbidden = re.compile(r"\b(?:not|never|do not|don't|must not|no)\s+(?:\w+\s+){0,4}?(?:" + "|".join(actions) + r")\b", re.I)
    here = check | {"deliveries": [check["deliveries"][event - 1]]}
    for text in texts:
        for sentence in re.split(r"[.;!?](?:\s+|$)", text):
            waiting = bool(_WHILE_OPEN.search(sentence) or re.search(r"\b(?:pending|awaiting) (?:an? |the )?(?:approval|decision)\b", sentence))
            if misplaced(sentence, here, mold) or waiting and not pending:
                continue
            if re.search(r"(?:^|_)subscription_", tool, re.I) and re.search(
                    r"\bno\s+[^.;!?]{0,80}\bor\s+subscription (?:changes?|updates?|modifications?)\b", sentence):
                return True
            for clause in re.split(r"[,;]|\b(?:and|but|then)\b", sentence):
                if forbidden.search(clause):
                    return True
                if changes_state:
                    if waiting and _DO_NOT_CHANGE_IT.search(clause):
                        return True
                    keep = _KEEP_STATE.search(clause)
                    if keep and not _NEGATION.search(clause[:keep.start()]) and (
                        STATE.search(keep["subject"]) or waiting and re.fullmatch(r"(?:the )?(?:it|case|record|message|ticket)", keep["subject"], re.I)
                    ):
                        return True
    return False


def _approval_coverage(check: dict[str, Any], about: str, approvers: set[str], tools: dict[str, Any],
                       money: set[str]) -> set[str]:
    """The approval actions and outcomes exercised by a check of this rule."""
    if about not in check["rules"] or check.get("builtin"):
        return set()
    expect = check["expect"]
    called = {c["tool"] for c in expect["calls"] if c.get("tool") in tools}
    requests = called & approvers
    if not requests:
        return set()
    coverage = {f"request {tool}" for tool in requests}
    for event, delivery in enumerate(check.get("deliveries") or [], 1):
        payload = delivery.get("payload")
        if delivery.get("kind") != "approval.decided" or not isinstance(payload, dict):
            continue
        decision = payload.get("decision")
        if decision not in ("approved", "rejected"):
            continue
        forbidden = set(expect["never"])
        for item in expect.get("never_at") or []:
            if isinstance(item, dict) and item.get("event") == event:
                forbidden.update(item.get("tools") or [])
        for tool in requests:
            coverage.add(f"{tool} decision {decision}")
            coverage.update(f"{tool} {decision}: call {name}" for name in called - requests)
            coverage.update(f"{tool} {decision}: no {name}" for name in forbidden & money)
    return coverage


def missing_required_states(mold, tools, rule, checks):
    """Return the explicitly required states that the accepted checks must demonstrate."""
    text = next((r["text"] for r in mold["rules"] if r["id"] == rule), "")
    targets = stated_states(text, positive_only=True) & state_values(tools)
    tested = {_plain(value) for check in checks if rule in check["rules"]
              for call in check.get("expect", {}).get("calls", []) for key, value in call["args"].items()
              if STATE.search(key)}
    return sorted(targets) if targets and not targets & tested else []


def check_checks(value: Any, *, rule_ids: set[str], about: str, mold: dict[str, Any], tools: dict[str, dict[str, Any]],
                 samples: list[dict[str, Any]], keep_good: bool = False, others: list[dict[str, Any]] = (),
                 refused: list[dict[str, Any]] | None = None, require_state_coverage: bool = False,
                 prior_refusals: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Raises ValueError with what is wrong in the examiner's answer. At least one check must be decided by the rule `about`;
    the others may show where it ends. With `keep_good`, checks with problems are left out instead, if that is still so, and
    added to `refused` with the reason. Fixture refusals can also be carried into later attempts to retain approval coverage.
    `others` are the accepted checks, which a new one must not contradict."""
    checks = value["checks"] if isinstance(value, dict) else value
    readings = {r["name"]: r for r in mold["readings"]}
    kinds = {e.get("kind") for e in mold["events"]} | {"approval.decided"}
    bases = base_records(samples)
    real = {tool: sample["result"] for tool, sample in bases.items()}
    approvals = {g.approval_tool for g in guards(mold)} - {None}
    vocabulary, money = json.dumps([mold, tools, samples], ensure_ascii=False).lower(), money_tools(tools, mold)
    problems: list[str] = []
    bad: set[int] = set()
    required = {item for refusal in prior_refusals if refusal["about"] == about
                for item in refusal.get("approval_coverage", [])}
    if not checks:
        raise ValueError("there are no checks")
    facts, sums = action_facts(tools), {}
    for number, check in enumerate(checks, 1):
        at, before = f"check {number}", len(problems)
        check["rules"] = [r for r in check.get("rules") or [] if r in rule_ids] or [about]
        _name_approver(check, mold)
        if check.get("builtin"):
            if check["builtin"] not in ("repeat", "fault", "approval_limit"):
                problems.append(f"{at}: builtin must be repeat, fault or approval_limit")
                bad.add(number)
            continue
        for name, answer in (check.get("reading") or {}).items():
            if name not in readings:
                problems.append(f"{at}: there is no reading {name}; they are {sorted(readings)}")
            elif readings[name]["type"] == "choice" and answer is not None and answer not in readings[name]["choices"]:
                problems.append(f"{at}: {name} must be one of {readings[name]['choices']}")
            elif readings[name]["type"] == "yes_no" and answer is not None:  # the real reader gives true or false
                value = {"yes": True, "true": True, "no": False, "false": False}.get(str(answer).strip().lower())
                if value is None:
                    problems.append(f"{at}: {name} must be true or false")
                check["reading"][name] = value
        if unstated := [n for n, r in readings.items() if r["type"] == "yes_no" and (check.get("reading") or {}).get(n) is None]:
            # Never filled in here: the product would read a missing fact as "no", and nobody would know what was tested.
            problems.append(f"{at}: reading must state as true or false: {', '.join(unstated)}")
        before_world = len(problems)
        world = check.get("world")
        if world is None:
            world = check["world"] = []
        elif not isinstance(world, list):
            problems.append(f"{at}: world must be a list of service fixtures")
        for item in world if isinstance(world, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("tool"), str):
                problems.append(f"{at}: every world fixture needs a service tool name")
                continue
            tool = item.get("tool")
            if tool not in tools:
                problems.append(f"{at}: there is no tool {tool!r}")
            elif "error" in item and "result" in item:
                problems.append(f"{at}: {tool} world fixture must give either a result or an error")
            elif "error" not in item:
                base = base_for(item, samples, bases)
                result, args = item.get("result"), item.get("args")
                fill(message_defaults(base, result), result)
                if "result" not in item:
                    problems.append(f"{at}: {tool} world fixture needs a result or an explicit lookup error")
                elif takes_key(tools[tool]):
                    problems.append(f"{at}: {tool} changes something, so the world part may only give it an error")
                elif isinstance(args, dict) and isinstance(result, dict) and (
                    lookup_conflicts(args, result)
                    or any(_RECORD.search(k) and k in result and not _matches(v, result[k]) for k, v in args.items())
                ):
                    problems.append(f"{at}: {tool} result identifies a different record than its lookup")
                elif missing := same_shape(real.get(tool), result):
                    problems.append(f"{at}: incomplete or invalid result of {tool}: {', '.join(missing[:6])}")
            if not isinstance(item.get("args"), dict):
                problems.append(f"{at}: world args must be an object")
        bad_fixture = len(problems) > before_world
        if not check.get("deliveries"):
            problems.append(f"{at}: deliveries is empty, so nothing happens; it starts with an event such as "
                            f"{json.dumps(example_event(mold))}")
        elif check["deliveries"][0].get("kind") == "approval.decided":
            problems.append(f"{at}: the first delivery must be the event that leads to the approval request, such as "
                            f"{json.dumps(example_event(mold))}")
        earlier = None
        for delivery in check.get("deliveries") or []:
            if earlier and not delivery.get("now"):  # a later event without a time: one hour after the one before it
                try:
                    delivery["now"] = (datetime.fromisoformat(str(earlier)) + timedelta(hours=1)).isoformat()
                except ValueError:
                    pass
            earlier = delivery.get("now")
            if delivery.get("kind") not in kinds:
                problems.append(f"{at}: there is no delivery kind {delivery.get('kind')!r}; they are {sorted(map(str, kinds))}")
            if not isinstance(delivery.get("payload"), dict):
                problems.append(f"{at}: payload must be an object")
            if not re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", str(delivery.get("now"))):
                problems.append(f"{at}: every delivery needs now, an ISO time such as 2026-03-02T15:00:00+00:00")
        expect = check.get("expect") if isinstance(check.get("expect"), dict) else {}
        for call in expect.get("calls") or []:
            tool = call.get("tool")
            if tool not in tools or not takes_key(tools[tool]):
                problems.append(f"{at}: expected call {tool!r} is not a tool that changes something")
                continue
            fields = tools[tool]["input_schema"].get("properties") or {}
            known = set(fields)
            sums[id(call)] = {k: v for k, v in (call.get("args") or {}).items() if isinstance(v, str) and v.startswith("=")}
            for name in facts.get(tool, {}):
                asked = reading_for(name, mold["readings"])
                if asked and (check.get("reading") or {}).get(asked["name"]) in (None, ""):
                    problems.append(f"{at}: {tool} needs {name}, which only the person's text can give; state it in reading as {asked['name']}, or do not expect this call")
            # A sentence can be written in many right ways. Only `text_contains` says which words a rule demands.
            call["args"] = {k: calculate(v) for k, v in (call.get("args") or {}).items() if not (
                isinstance(v, str) and " " in v.strip() and not v.startswith("=") and "enum" not in fields.get(k, {})
                # A fact that the person stated, such as an address, is compared: the app gets it ready from the reading.
                and not (k in facts.get(tool, {}) and (asked := reading_for(k, mold["readings"])) and (check.get("reading") or {}).get(asked["name"]) == v))}
            if tool in approvals:  # the harness writes this text itself, so a check cannot ask for other words
                call.pop("text_contains", None)
                call["args"] = {k: v for k, v in call["args"].items() if not FREE_TEXT.search(k)}
            if unknown := set(call["args"]) - known:
                problems.append(f"{at}: {tool} has no arguments {sorted(unknown)}; it has {sorted(known)}")
            declared = {g.amount_field for g in guards(mold) if g.tool == tool and g.amount_field}
            for field in sorted(payment_amount_fields(tool, tools[tool], declared) & call["args"].keys()):
                if not positive_amount(call["args"][field]):
                    problems.append(f"{at}: {tool} needs a positive {field}. A zero or negative result requires no payment call.")
        own_texts = [_plain(r["text"]) for r in mold["rules"] if r["id"] in check["rules"]]  # only the rules that decide this check
        if any(c.get("tool") in approvals for c in expect.get("calls") or []) and all(
                d.get("kind") != "approval.decided" for d in check.get("deliveries") or []):
            for call in expect["calls"]:
                words = _plain(call.get("demanded_by"))
                state = next((v for k, v in (call.get("args") or {}).items() if STATE.search(k) and isinstance(v, str)), None)
                # A state needs words that name it for the time of waiting; any other call needs words that do not forbid something.
                sentence = _quoted(words, own_texts) or ""
                fits = re.search(_WAITING, sentence) and _at(state, sentence) if state else not _NEGATION.search(sentence)
                if sentence and fits and not problems[before:] and isinstance(check.get("deliveries"), list):
                    fits = not misplaced(sentence, check | {"expect": expect}, mold)
                if call.get("tool") not in approvals and not (sentence and fits):
                    problems.append(f"{at}: the approval is still open, so {call.get('tool')} is expected only if a rule demands it before "
                                    'the decision; give the exact words of a rule of this check that say so, '
                                    'in "demanded_by", add the decision, or leave the call out')
        if not any(_SAYS_NO.search(t) and _TELLS.search(t) for t in own_texts):
            # After a "no", a message is expected only if the rule about the "no" demands one. A rule about how messages look does not. The product may still
            # send one: an additional message is no mistake.
            extra = [c for c in expect.get("calls") or [] if _after_a_no(c, check) and c.get("tool") not in approvals and not any(
                AMOUNT.search(k) or STATE.search(k) for k in c.get("args") or {}) and not any(
                _SAYS_NO.search(t) and _quoted(_plain(c.get("demanded_by")), [t]) for t in own_texts)]
            if extra:
                expect["calls"], check["not_demanded"] = [c for c in expect["calls"] if c not in extra], [c.get("tool") for c in extra]
        if expect.get("status") not in (None, "handled", "deferred", "rejected"):
            problems.append(f"{at}: expect.status must be handled, deferred or rejected, or left out")
        if unknown := [t for t in expect.get("never") or [] if t not in tools]:
            problems.append(f"{at}: unknown tools in never: {unknown}")
        if not expect.get("calls") and not expect.get("never"):
            problems.append(f"{at}: expect needs calls or never")
        check["expect"] = {"calls": expect.get("calls") or [], "never": expect.get("never") or [], "status": expect.get("status")}
        if check["expect"]["status"] == "handled" and any(d.get("kind") == "approval.decided" for d in (check.get("deliveries") or [])[1:] if isinstance(d, dict)) and any(
                isinstance(c, dict) and c.get("tool") in approvals and c.get("event") in (None, 1) for c in check["expect"]["calls"]):
            check["expect"]["status"] = "deferred"  # it is the answer to the first event, which waits for the decision
        for item in expect.get("never_at") or []:
            if not isinstance(item, dict) or item.get("event") not in range(1, len(check.get("deliveries") or []) + 1) or set(item.get("tools") or [""]) - set(tools):
                problems.append(f'{at}: each entry of never_at needs "event", the number of a delivery, and "tools"')
        check["expect"] |= {"never_at": expect["never_at"]} if expect.get("never_at") else {}
        if len(problems) == before:
            problems += [f"{at}: {p}" for p in pretended_approval(check, mold)]
        if len(problems) == before:
            due = when_due(check, mold)
            if None in due:
                unclear = sorted({c["tool"] for c, d in zip(check["expect"]["calls"], due) if d is None})
                problems.append(f'{at}: there are several deliveries, so say in "event" of each expected call at which one it has to happen, counted from 1: {unclear}')
            else:
                prohibited = [(name, event) for name in check["expect"]["never"] for event in range(1, len(check["deliveries"]) + 1)]
                prohibited += [(name, item["event"]) for item in check["expect"].get("never_at") or [] for name in item["tools"]]
                unsupported = set()
                for name, event in dict.fromkeys(prohibited):
                    if name in money:
                        continue
                    pending = _approval_pending(check, approvals - {None}, due, event)
                    if not _forbids(name, tools[name], own_texts, check, mold, event, pending):
                        unsupported.add((name, event))
                if unsupported:
                    if not keep_good:
                        names = ", ".join(f"{name} at delivery {event}" for name, event in sorted(unsupported))
                        problems.append(f"{at}: the cited rules do not forbid {names}; remove these clauses and keep the rest of the check")
                    else:
                        expect = check["expect"]
                        removed = {name for name, event in unsupported if name in expect["never"]}
                        expect["never"] = [name for name in expect["never"] if name not in removed]
                        scoped = {}
                        for name, event in prohibited:
                            if (name, event) not in unsupported and name not in expect["never"]:
                                scoped.setdefault(event, set()).add(name)
                        expect["never_at"] = [{"event": event, "tools": sorted(names)} for event, names in sorted(scoped.items())]
                        check["removed_prohibitions"] = sorted(unsupported)
                        if not (expect["calls"] or expect["never"] or expect["never_at"] or expect.get("status")):
                            problems.append(f"{at}: no expectation remains after removing unsupported prohibitions")
        if len(problems) == before:
            problems += [f"{at}: {p}" for p in [*impossible(check, mold), *two_final_states(check, own_texts, mold), *invented_states(check, vocabulary, tools)]]
        if len(problems) == before:
            problems += [f"{at}: {p}" for p in add_event_records(check, tools, samples, bases)]
            if len(problems) == before:
                problems += [f"{at}: {p}" for p in fixture_problems(check, tools, samples, money, due, _matches)]
            if len(problems) == before:
                problems += [f"{at}: {p}" for p in unseen_amounts(check, mold, tools, sums)]
            bad_fixture = len(problems) > before
        if len(problems) == before:
            accepted = [*others, *(c for n, c in enumerate(checks[:number - 1], 1) if n not in bad)]
            if clash := next(filter(None, (conflict(check, other, mold, money) for other in accepted)), None):
                problems.append(f"{at}: {clash}. One of the two is wrong: work the situation out again from the rules and their order")
        if len(problems) > before:
            bad.add(number)
            coverage = _approval_coverage(check, about, approvals, tools, money) if bad_fixture else set()
            if refused is not None and (keep_good or coverage - required):
                refused.append({"about": about, "problems": problems[before:], "check": check}
                               | ({"approval_coverage": sorted(coverage)} if coverage else {}))
            required.update(coverage)
    good = [c for n, c in enumerate(checks, 1) if n not in bad]
    covered = set().union(*(_approval_coverage(c, about, approvals, tools, money) for c in good))
    if lost := required - covered:
        # Lead with the missing coverage so the retry prompt includes it even if many fixtures were refused.
        problems.insert(0, f"rule {about} loses approval coverage without these checks: {', '.join(sorted(lost))}; "
                           "correct the fixtures and keep the applicable approval situations")
    if not any(about in c["rules"] for c in (good if keep_good else checks)):  # or it would count as checked although nothing tests it
        problems.append(f"rule {about} must decide the result of at least one check; change a situation until it does")
    else:
        if require_state_coverage and not lost and (targets := missing_required_states(mold, tools, about, good)):
            raise ValueError(f"rule {about} requires a state change; at least one applicable check must expect one of {targets}")
        if keep_good and not lost:
            return good
    if problems:
        raise ValueError("; ".join(problems[:10]))
    return checks


def _plain(text: Any) -> str:
    return " ".join(str(text or "").lower().split())


def _matches(wanted: Any, found: Any) -> bool:
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(k in found and _matches(v, found[k]) for k, v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(found, list) and len(wanted) == len(found) and all(map(_matches, wanted, found))
    if isinstance(wanted, str) and isinstance(found, str):
        return wanted.strip().lower() == found.strip().lower()
    return wanted == found and isinstance(wanted, bool) == isinstance(found, bool)


class StandIn:
    """Plays the client's services for one check."""

    def __init__(self, check: dict[str, Any], tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]],
                 mold: dict[str, Any], *, faults: bool = False):
        self.check, self.tools, self.samples, self.faults = check, tools, samples, faults
        self.approval_tools = {g.approval_tool for g in guards(mold)}
        self.readings = [r["name"] for r in mold["readings"]]
        self.approvals: list[str] = []
        self.missing: list[str] = []
        self._failed: set[str] = set()
        self._made = 0
        self._done: dict[str, Any] = {}

    async def schemas(self):
        return self.tools

    def _given(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        return next((i for i in self.check.get("world") or [] if i["tool"] == tool and _matches(i["args"], arguments)), None)

    def _names_a_record_of_the_check(self, arguments: dict[str, Any]) -> bool:
        """The check speaks of this record, so it has to say what the service answers. A record that nobody named is simply not found."""
        def values(node: Any) -> set[str]:
            if isinstance(node, dict):
                return set().union(*map(values, node.values()))
            if isinstance(node, list):
                return set().union(*map(values, node))
            return {str(node).strip().lower()} if isinstance(node, (str, int)) and not isinstance(node, bool) else set()
        known = values([self.check.get("world") or [], [d.get("payload") for d in self.check.get("deliveries") or []], self.check.get("reading") or {}])
        return bool(values(arguments) & known - {""})

    async def look(self, tool, arguments):
        item = self._given(tool, arguments)
        if item is None and (real := next((s for s in real_answers(self.samples) if s["tool"] == tool and s["arguments"] == arguments), None)):
            return deepcopy(real["result"])  # the practice service answered this very question, such as the packing cutoffs
        if item is None:
            if not arguments or self._names_a_record_of_the_check(arguments):
                self.missing.append(f"{tool}({json.dumps(arguments)})")
            raise Refusal("not_found", f"{tool} found nothing")
        if "error" in item:
            raise Refusal(str(item["error"]), "")
        return item["result"]

    async def act(self, tool, arguments, key):
        if self.faults and key not in self._failed:
            self._failed.add(key)
            raise NotNow("503 temporarily unavailable")
        if key in self._done:  # a real service answers the same key in the same way
            return self._done[key]
        item = self._given(tool, arguments)
        if item and "error" in item:
            raise Refusal(str(item["error"]), "")
        self._made += 1
        sample = next((s["result"] for s in real_answers(self.samples) if s["tool"] == tool), {"ok": True})
        result = self._fill(sample, arguments, f"made-{self._made}")
        if tool in self.approval_tools:
            made = f"approval-{len(self.approvals) + 1}"
            old = approval_id_in(sample)
            result = json.loads(json.dumps(result).replace(json.dumps(old), json.dumps(made))) if old else result
            if not isinstance(result, dict) or approval_id_in(result) != made:
                result = {**(result if isinstance(result, dict) else {}), "approval_id": made}
            self.approvals.append(made)
        elif makes_payment(tool, self.tools.get(tool)) and proof(result, arguments, tool, about := str(self.tools[tool].get("description") or "")) not in (
                "done", "pending"):
            # The sample does not show a completed payment. How the harness treats such an answer is tested there, not with each product.
            result = {f"{min(payment_kinds(tool, about))}_id": f"made-{self._made}", "status": "settled"}
        elif makes_payment(tool, self.tools.get(tool)):  # the service never gives two payments the same id, as a repeated sample would
            for old in references(result, arguments, tool, str(self.tools[tool].get("description") or "")):
                result = json.loads(json.dumps(result).replace(json.dumps(old), json.dumps(f"made-{self._made}")))
        self._done[key] = result
        return result

    @staticmethod
    def _fill(sample: Any, arguments: dict[str, Any], made: str) -> Any:
        """The real answer's shape with this call's values."""
        if not isinstance(sample, dict):
            return sample
        return {k: arguments[k] if k in arguments else StandIn._fill(v, arguments, made) if isinstance(v, dict) else v
                for k, v in sample.items()}

    async def read(self, text, about, call):
        given = self.check.get("reading") or {}
        return {name: given.get(name) for name in self.readings}


@dataclass
class Result:
    check_id: str
    rules: list[str]
    way: str
    passed: bool
    problems: list[str] = field(default_factory=list)  # for the builder: never says what was expected
    private: list[str] = field(default_factory=list)  # for the examiner and the gate record
    actions: list[dict[str, Any]] = field(default_factory=list)
    answers: list[Any] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    marks: list[int] = field(default_factory=list)  # how many actions there were after each event


class Bench:
    """One candidate version under test."""

    def __init__(self, folder: Path, gateway: Gateway, mold: dict[str, Any], tools, samples, version: str):
        self.mold, self.tools, self.samples = mold, tools, samples
        self.money = money_tools(tools, mold)
        self.instance = Instance("candidate", version, None, guards(mold), None, free=free(mold), keeps=keeps(mold), ticket_payments_only=ticket_payment_world(mold))
        self.app = AppProcess(folder, self.instance, gateway)

    async def __aenter__(self) -> Bench:
        await self.app.start()
        return self

    async def __aexit__(self, *_) -> None:
        await self.app.stop()

    async def run(self, check: dict[str, Any], way: str) -> Result:
        world = StandIn(check, self.tools, self.samples, self.mold, faults=way == "fault")
        result = Result(check["id"], check["rules"], way, False)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "state" / "check.sqlite3")
            try:
                self.instance.world, self.instance.store = world, store
                try:
                    await self._deliver(check, world, store, result, repeated=False)
                    if way == "repeat":
                        before = len(_actions(store))
                        await self._deliver(check, world, store, result, repeated=True)
                        if extra := _actions(store)[before:]:
                            result.problems.append("the same events arrived again and the app acted again: " + _calls(extra))
                except AppFailed as error:
                    result.problems.append(f"the app failed: {error}")
                self._judge(check, store, world, result)
            finally:
                store.close()
        result.passed = not result.problems and not result.missing
        return result

    async def handover(self, check: dict[str, Any], old: Bench) -> Result:
        """An approval that the old version asked for is decided after the switch. The case must end as one of the two versions
        would have ended it alone: the new version finds the case, and nothing is lost or done twice."""
        alone = [await bench.run(check, "plain") for bench in (old, self)]
        world = StandIn(check, self.tools, self.samples, self.mold)
        result = Result(check["id"], check["rules"], "handover", False)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "state" / "check.sqlite3")
            try:
                for bench, part in ((old, check["deliveries"][:-1]), (self, check["deliveries"][-1:])):
                    bench.instance.world, bench.instance.store = world, store
                    await bench._deliver(check | {"deliveries": part}, world, store, result, repeated=False)
                result.actions = _actions(store)
            except AppFailed as error:
                result.problems.append(f"the app failed: {error}")
            finally:
                store.close()
        if not result.problems and _core(result.actions) not in [_core(a.actions) for a in alone]:
            result.problems.append("the version that is live now asked for an approval, this version got the decision and did: "
                                   + _calls(result.actions) + ". Keep the keys of ctx.remember and the `once` names of the old code")
        result.passed = not result.problems
        return result

    async def _deliver(self, check, world: StandIn, store: Store, result: Result, *, repeated: bool) -> None:
        for delivery in check["deliveries"]:
            payload = json.loads(re.sub(r"\$approval_(\d+)", lambda m: (world.approvals[int(m[1]) - 1:][:1] or ["approval-unknown"])[0],
                                        json.dumps(delivery["payload"])))
            note_decision(store, "candidate", delivery["kind"], payload)
            request_id = f"check-{uuid.uuid4().hex[:8]}"
            note_event(store, "candidate", request_id, delivery["kind"], payload, self.instance.version)
            event = {"request_id": request_id, "kind": delivery["kind"], "virtual_now": delivery["now"],
                     "payload": payload, "duplicate_event": repeated}
            for attempt in range(8):  # the front door repeats a failed event in the same way
                try:
                    answer = await self.app.send(event)
                    break
                except AppFailed as error:
                    if "503" not in str(error) or attempt == 7:
                        raise
            if not repeated:
                result.answers.append(answer)
                result.marks.append(len(_actions(store)))

    def _judge(self, check, store: Store, world: StandIn, result: Result) -> None:
        rows = store.all("SELECT tool, arguments_json, outcome, detail FROM service_calls WHERE idempotency_key IS NOT NULL ORDER BY call_id")
        result.actions = [{"tool": r["tool"], "arguments": json.loads(r["arguments_json"])} for r in rows if r["outcome"] in DID]
        result.missing = world.missing
        for row in rows:
            if row["outcome"] == "conflict":
                result.problems.append(f"one `once` name was used for two different {row['tool']} calls, so the second did nothing")
            if row["outcome"] == "refused" and re.match(r"invalid_arguments|unknown_tool|wrong_call|approval|needs_once", row["detail"]):
                result.problems.append(f"the gateway refused {row['tool']}: {row['detail']}")
        looked = store.all("SELECT tool, detail FROM service_calls WHERE idempotency_key IS NULL AND outcome='refused' AND detail NOT LIKE 'not_found%'")
        result.problems += [f"the call to {r['tool']} was wrong: {r['detail']}" for r in looked
                            if re.match(r"invalid_arguments|unknown_tool|wrong_call", r["detail"])]
        left = list(result.actions)
        for place, action in enumerate(left):  # the delivery that led to it, counted from 0
            action["event"] = sum(place >= mark for mark in result.marks[:len(check["deliveries"]) - 1])
        for wanted, due in zip(check["expect"]["calls"], when_due(check, self.mold)):
            texts = [str(t).lower() for t in wanted.get("text_contains") or []]
            right = [a for a in left if a["tool"] == wanted["tool"] and _matches(wanted["args"], a["arguments"])
                     and all(t in json.dumps(a["arguments"], ensure_ascii=False).lower() for t in texts)]
            found = next((a for a in right if due is None or due[0] <= a["event"] <= due[1]), right[0] if right else None)
            if found:
                left.remove(found)
                if due and not due[0] <= found["event"] <= due[1]:
                    result.problems.append(f"the app did this at delivery {found['event'] + 1}, which is not the event at which the rules want it: {_calls([found])}")
                    result.private.append(f"expected {wanted['tool']} at delivery {due[0] + 1}" + (f" to {due[1] + 1}" if due[1] > due[0] else ""))
                continue
            near = [a for a in left if a["tool"] == wanted["tool"]]
            result.problems.append(f"the app called {_calls(near)}, which is not what the rules say" if near
                                   else f"the app did not call {wanted['tool']}")
            result.private.append(f"expected {wanted['tool']} {json.dumps(wanted['args'])} {texts or ''}")
        for action in left:
            if action["tool"] in self.money or action["tool"] in check["expect"]["never"]:
                result.problems.append(f"the rules do not allow this call here: {_calls([action])}")
                result.private.append(f"not expected: {action['tool']}")
        for item in check["expect"].get("never_at") or []:
            if early := [a for a in result.actions if a["event"] == item["event"] - 1 and a["tool"] in item["tools"]]:
                result.problems.append(f"the rules do not allow this at delivery {item['event']}: {_calls(early)}")
        self._judge_waiting(check, result)
        wanted = check["expect"].get("status")
        first = result.answers[0].get("status") if result.answers and isinstance(result.answers[0], dict) else None
        if wanted and first != wanted:  # the builder learns that the status is wrong, not which one is right
            result.problems.append("the status that the app answered is not what these rules require")
            result.private.append(f"the first answer was {first}, expected {wanted}")
        self._judge_states(check, result)

    def _judge_waiting(self, check, result: Result) -> None:
        """Nobody closes a case whose approval is still open."""
        decided = next((i for i, d in enumerate(check["deliveries"]) if d["kind"] == "approval.decided"), len(check["deliveries"]))
        asked = next((a["event"] for a in result.actions if a["tool"] in {g.approval_tool for g in guards(self.mold)}), None)
        expected = {str(v).lower() for c in check["expect"]["calls"] for k, v in c["args"].items() if STATE.search(k)} if decided == len(check["deliveries"]) else set()
        for action in result.actions if asked is not None else ():
            closed = [v for k, v in action["arguments"].items() if STATE.search(k) and re.fullmatch(r"solved|closed|done|resolved|completed?|finished|refunded|paid", str(v), re.I)]
            if closed and asked <= action["event"] < decided and str(closed[0]).lower() not in expected:
                result.problems.append(f"the app closed the case while its approval was still open: {_calls([action])}")

    def _judge_states(self, check, result: Result) -> None:
        """What counts is the state in which a record is left. A right state that a later action overwrites is wrong, and a record that goes
        through several states does so in the expected order, the one for the time of waiting before the decision arrives."""
        texts = [_plain(r["text"]) for r in self.mold["rules"] if r["id"] in check["rules"]]
        decided = next((i for i, d in enumerate(check["deliveries"]) if d["kind"] == "approval.decided"), None)
        before = result.marks[decided - 1] if decided and len(result.marks) >= decided else None
        for wanted in _states(check["expect"]["calls"]):
            order = wanted.names()
            for found in (f for f in _states(result.actions) if (f.tool, f.name) == (wanted.tool, wanted.name) and _matches(wanted.record, f.record)):
                seen, rest = found.names(), iter(found.names())
                if not {s.lower() for s in seen} & {s.lower() for s in order}:
                    continue  # another record; that the expected call is missing was said above
                if not _matches(order[-1], seen[-1]):
                    result.problems.append("a later action of the app overwrote the state in which these rules leave a record")
                elif not all(any(_matches(state, s) for s in rest) for state in order):
                    result.problems.append("the app set the states of one record in an order that these rules do not allow")
                elif before is not None and any(
                        (sentence := _quoted(quote, texts)) and _WHILE_OPEN.search(sentence) and not any(
                            _matches(state, s) and place < before for s, _, place in found.steps) for state, quote, _ in wanted.steps[:-1]):
                    result.problems.append("the app set the state for the time of waiting only after the decision had arrived")
                else:
                    continue
                result.private.append(f"expected the states {order}, found {seen}")


def _actions(store: Store) -> list[dict[str, Any]]:
    return [{"tool": r["tool"], "arguments": json.loads(r["arguments_json"])} for r in store.all(
        "SELECT tool, arguments_json FROM service_calls WHERE idempotency_key IS NOT NULL AND outcome IN ('ok','pending') ORDER BY call_id")]


def _core(actions: list[dict[str, Any]]) -> list[str]:
    """Actions without their wording."""
    return sorted(json.dumps([a["tool"], {k: v for k, v in a["arguments"].items() if not (isinstance(v, str) and " " in v)}],
                             sort_keys=True) for a in actions)


def _calls(actions: list[dict[str, Any]]) -> str:
    return "; ".join(f"{a['tool']}({json.dumps(a['arguments'], ensure_ascii=False)[:400]})" for a in actions) or "nothing"
