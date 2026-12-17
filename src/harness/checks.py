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
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .apps import AppFailed, AppProcess, note_decision
from .gateway import Gateway, Instance, NotNow, Refusal, approval_id_in, takes_key
from .mold import guards
from .store import Store

AMOUNT = re.compile(r"amount|cents|price|total|credit", re.I)
STATE = re.compile(r"status|state|stage", re.I)
WAYS = ("plain", "repeat", "fault")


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
    for sample in samples:
        old = found.get(sample["tool"])
        if "result" in sample and (old is None or len(json.dumps(sample["result"])) > len(json.dumps(old["result"]))):
            found[sample["tool"]] = sample
    return found


def _is_lookup(value: Any) -> bool:
    """Records under their own ids, such as {"L1": {...}, "L2": {...}}. Like a list, it may hold other entries in another case."""
    if not (isinstance(value, dict) and len(value) > 1 and all(isinstance(v, dict) for v in value.values())
            and all(re.search(r"[A-Z0-9]", str(k)) for k in value)):
        return False
    fields = [set(v) for v in value.values()]
    return 2 * len(set.intersection(*fields)) >= len(set.union(*fields)) > 0


def fill(base: Any, given: Any) -> None:
    """The examiner was told: a field that you leave out keeps the value of the base record."""
    if _is_lookup(base) and isinstance(given, dict):
        for item in given.values():
            fill(next(iter(base.values())), item)
    elif isinstance(base, dict) and isinstance(given, dict):
        for key, value in base.items():
            if key not in given:
                given[key] = json.loads(json.dumps(value))
            else:
                fill(value, given[key])
    elif isinstance(base, list) and base and isinstance(given, list):
        for item in given:
            fill(base[0], item)


def example_event(mold: dict[str, Any]) -> dict[str, Any]:
    event = next((e for e in mold["events"] if e.get("kind") != "approval.decided"), mold["events"][0])
    payload = event.get("payload")
    return {"kind": event.get("kind"), "now": "2027-03-10T12:00:00+00:00",
            "payload": {k: f"{k}-1" for k in payload} if isinstance(payload, dict) else {}}


def add_event_records(check: dict[str, Any], tools: dict[str, dict[str, Any]], bases: dict[str, dict[str, Any]]) -> None:
    """The record that an event is about always exists. If the check does not mention it, it is like the base record."""
    world = check.setdefault("world", [])
    for delivery in check["deliveries"]:
        payload = delivery["payload"]
        for tool, base in bases.items():
            needed = tools[tool]["input_schema"].get("required") or []
            if needed and not takes_key(tools[tool]) and all(n in payload for n in needed) and not any(i["tool"] == tool for i in world):
                args = {n: payload[n] for n in needed}
                result = json.loads(json.dumps(base["result"]))
                if isinstance(result, dict):
                    result |= {k: v for k, v in args.items() if k in result}
                world.append({"tool": tool, "args": args, "result": result})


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
    if isinstance(sample, list) and sample and isinstance(given, list):
        return [p for item in given for p in same_shape(sample[0], item, where)]
    return []


def impossible(check: dict[str, Any], mold: dict[str, Any]) -> list[str]:
    """What no correct product could do. The gateway refuses an amount above the limit without its approval, whatever the app does,
    so a check that expects such a payment can only fail. The limit stays; the check has to change."""
    if check.get("builtin"):
        return []
    calls, found = check["expect"]["calls"], []
    approved = any(d["kind"] == "approval.decided" and d["payload"].get("decision") == "approved" for d in check["deliveries"])
    for guard in guards(mold):
        asked = [c["args"].get(guard.approval_amount_field) for c in calls if c["tool"] == guard.approval_tool]
        for amount in (c["args"].get(guard.amount_field) for c in calls if c["tool"] == guard.tool):
            if guard.limit is not None and (not _number(amount) or amount <= guard.limit):
                continue
            why = "has no settled limit" if guard.limit is None else f"is above the limit {guard.limit}"
            if guard.approval_tool is None:
                found.append(f"{guard.tool} needs an approval that no service can give, so it is never called: the case goes to a person")
            elif not asked or not approved:
                found.append(f"{guard.tool} of {amount} {why}, so it needs {guard.approval_tool} in expect.calls and "
                             "a delivery approval.decided with decision approved; or expect only the request; or use an amount within the limit")
            elif _number(amount) and all(_number(a) and a < amount for a in asked):
                found.append(f"{guard.tool} of {amount} is more than the approval of {max(asked)} allows")
    return found


def _instant(text: Any) -> str:
    """One moment, written in one way. A limit can fall within a day, so the hour belongs to the situation."""
    try:
        found = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return str(text)
    return (found if found.tzinfo else found.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


_WAITING = r"\b(?:while|until|before|during|meanwhile|first|as long as|in the meantime)\b"
_NEGATION = re.compile(r"\b(?:not|never|no|don't|doesn't|without)\b", re.I)


def _states(calls: list[dict[str, Any]], like: str = "") -> dict[str, list[tuple[str, str]]]:
    """For each record the states that calls set, in their order, with the words of the rule that is quoted for each."""
    found: dict[str, list[tuple[str, str]]] = {}
    wanted = json.loads(like) if like else None
    for call in calls:
        args = call["args"] if "args" in call else call["arguments"]
        for name, value in args.items():
            if STATE.search(name) and isinstance(value, str):
                rest = {k: v for k, v in args.items() if k != name}
                if wanted and wanted[:2] == [call["tool"], name]:
                    rest = {k: v for k, v in rest.items() if k in wanted[2]}  # an action also has texts that no check compares
                found.setdefault(json.dumps([call["tool"], name, rest], sort_keys=True), []).append((value, _plain(call.get("demanded_by"))))
    return found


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


def _quoted(words: str, rule_texts: list[str]) -> bool:
    return len(words) >= 12 and any(words in text for text in rule_texts)


def two_final_states(check: dict[str, Any], rule_texts: list[str]) -> list[str]:
    """One record ends in one state. An earlier state counts only if a rule of this check demands it before the next one."""
    found = []
    for states in _states(check["expect"]["calls"]).values():
        for (state, quote), (later, _) in zip(states, states[1:]):
            if state != later and not (_quoted(quote, rule_texts) and _demands_first(quote, state, later)):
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


def check_checks(value: Any, *, rule_ids: set[str], about: str, mold: dict[str, Any], tools: dict[str, dict[str, Any]],
                 samples: list[dict[str, Any]], keep_good: bool = False, others: list[dict[str, Any]] = (),
                 refused: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Raises ValueError with what is wrong in the examiner's answer. At least one check must be decided by the rule `about`;
    the others may show where it ends. With `keep_good`, checks with problems are left out instead, if that is still so, and
    added to `refused` with the reason. `others` are the accepted checks, which a new one must not contradict."""
    checks = value["checks"] if isinstance(value, dict) else value
    readings = {r["name"]: r for r in mold["readings"]}
    kinds = {e.get("kind") for e in mold["events"]} | {"approval.decided"}
    bases = base_records(samples)
    real = {tool: sample["result"] for tool, sample in bases.items()}
    approvals = {g.approval_tool for g in guards(mold)}
    vocabulary, money = json.dumps([mold, tools, samples], ensure_ascii=False).lower(), money_tools(tools, mold)
    problems: list[str] = []
    bad: set[int] = set()
    if not checks:
        raise ValueError("there are no checks")
    for number, check in enumerate(checks, 1):
        at, before = f"check {number}", len(problems)
        check["rules"] = [r for r in check.get("rules") or [] if r in rule_ids] or [about]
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
        for item in check.get("world") or []:
            tool = item.get("tool")
            if tool not in tools:
                problems.append(f"{at}: there is no tool {tool!r}")
            elif "error" not in item:
                fill(real.get(tool), item.get("result"))
                if takes_key(tools[tool]):
                    problems.append(f"{at}: {tool} changes something, so the world part may only give it an error")
                elif missing := same_shape(real.get(tool), item.get("result")):
                    problems.append(f"{at}: result of {tool}: {', '.join(missing[:6])}")
            if not isinstance(item.get("args"), dict):
                problems.append(f"{at}: world args must be an object")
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
            # A sentence can be written in many right ways. Only `text_contains` says which words a rule demands.
            call["args"] = {k: calculate(v) for k, v in (call.get("args") or {}).items() if not (
                isinstance(v, str) and " " in v.strip() and not v.startswith("=") and "enum" not in fields.get(k, {}))}
            if unknown := set(call["args"]) - known:
                problems.append(f"{at}: {tool} has no arguments {sorted(unknown)}; it has {sorted(known)}")
        own_texts = [_plain(r["text"]) for r in mold["rules"] if r["id"] in check["rules"]]  # only the rules that decide this check
        if any(c.get("tool") in approvals for c in expect.get("calls") or []) and all(
                d.get("kind") != "approval.decided" for d in check.get("deliveries") or []):
            for call in expect["calls"]:
                words = _plain(call.get("demanded_by"))
                state = next((v for k, v in (call.get("args") or {}).items() if STATE.search(k) and isinstance(v, str)), None)
                # A state needs words that name it for the time of waiting; any other call needs words that do not forbid something.
                fits = re.search(_WAITING, words) and _at(state, words) if state else not _NEGATION.search(words)
                if call.get("tool") not in approvals and not (_quoted(words, own_texts) and fits):
                    problems.append(f"{at}: the approval is still open, so {call.get('tool')} is expected only if a rule demands it before "
                                    'the decision; give the exact words of a rule of this check that say so, '
                                    'in "demanded_by", add the decision, or leave the call out')
        if expect.get("status") not in (None, "handled", "deferred", "rejected"):
            problems.append(f"{at}: expect.status must be handled, deferred or rejected, or left out")
        if unknown := [t for t in expect.get("never") or [] if t not in tools]:
            problems.append(f"{at}: unknown tools in never: {unknown}")
        if not expect.get("calls") and not expect.get("never"):
            problems.append(f"{at}: expect needs calls or never")
        check["expect"] = {"calls": expect.get("calls") or [], "never": expect.get("never") or [], "status": expect.get("status")}
        if len(problems) == before:
            problems += [f"{at}: {p}" for p in [*impossible(check, mold), *two_final_states(check, own_texts), *invented_states(check, vocabulary, tools)]]
        if len(problems) == before:
            add_event_records(check, tools, bases)
            accepted = [*others, *(c for n, c in enumerate(checks[:number - 1], 1) if n not in bad)]
            if clash := next(filter(None, (conflict(check, other, mold, money) for other in accepted)), None):
                problems.append(f"{at}: {clash}. One of the two is wrong: work the situation out again from the rules and their order")
        if len(problems) > before:
            bad.add(number)
            if keep_good and refused is not None:
                refused.append({"about": about, "problems": problems[before:], "check": check})
    good = [c for n, c in enumerate(checks, 1) if n not in bad]
    if not any(about in c["rules"] for c in (good if keep_good else checks)):  # or it would count as checked although nothing tests it
        problems.append(f"rule {about} must decide the result of at least one check; change a situation until it does")
    elif keep_good:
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

    async def schemas(self):
        return self.tools

    def _given(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        return next((i for i in self.check.get("world") or [] if i["tool"] == tool and _matches(i["args"], arguments)), None)

    async def look(self, tool, arguments):
        item = self._given(tool, arguments)
        if item is None:
            self.missing.append(f"{tool}({json.dumps(arguments)})")
            raise Refusal("not_found", f"{tool} found nothing")
        if "error" in item:
            raise Refusal(str(item["error"]), "")
        return item["result"]

    async def act(self, tool, arguments, key):
        if self.faults and key not in self._failed:
            self._failed.add(key)
            raise NotNow("503 temporarily unavailable")
        item = self._given(tool, arguments)
        if item and "error" in item:
            raise Refusal(str(item["error"]), "")
        self._made += 1
        sample = next((s["result"] for s in self.samples if s["tool"] == tool and "result" in s), {"ok": True})
        result = self._fill(sample, arguments, f"made-{self._made}")
        if tool in self.approval_tools:
            made = f"approval-{len(self.approvals) + 1}"
            old = approval_id_in(sample)
            result = json.loads(json.dumps(result).replace(json.dumps(old), json.dumps(made))) if old else result
            if not isinstance(result, dict) or approval_id_in(result) != made:
                result = {**(result if isinstance(result, dict) else {}), "approval_id": made}
            self.approvals.append(made)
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


class Bench:
    """One candidate version under test."""

    def __init__(self, folder: Path, gateway: Gateway, mold: dict[str, Any], tools, samples, version: str):
        self.mold, self.tools, self.samples = mold, tools, samples
        self.money = money_tools(tools, mold)
        self.instance = Instance("candidate", version, None, guards(mold), None)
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
        result.passed = not result.problems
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
            event = {"request_id": f"check-{uuid.uuid4().hex[:8]}", "kind": delivery["kind"], "virtual_now": delivery["now"],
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

    def _judge(self, check, store: Store, world: StandIn, result: Result) -> None:
        rows = store.all("SELECT tool, arguments_json, outcome, detail FROM service_calls WHERE idempotency_key IS NOT NULL ORDER BY call_id")
        result.actions = [{"tool": r["tool"], "arguments": json.loads(r["arguments_json"])} for r in rows if r["outcome"] == "ok"]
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
        for wanted in check["expect"]["calls"]:
            texts = [str(t).lower() for t in wanted.get("text_contains") or []]
            found = next((a for a in left if a["tool"] == wanted["tool"] and _matches(wanted["args"], a["arguments"])
                          and all(t in json.dumps(a["arguments"], ensure_ascii=False).lower() for t in texts)), None)
            if found:
                left.remove(found)
                continue
            near = [a for a in left if a["tool"] == wanted["tool"]]
            result.problems.append(f"the app called {_calls(near)}, which is not what the rules say" if near
                                   else f"the app did not call {wanted['tool']}")
            result.private.append(f"expected {wanted['tool']} {json.dumps(wanted['args'])} {texts or ''}")
        for action in left:
            if action["tool"] in self.money or action["tool"] in check["expect"]["never"]:
                result.problems.append(f"the rules do not allow this call here: {_calls([action])}")
                result.private.append(f"not expected: {action['tool']}")
        wanted = check["expect"].get("status")
        first = result.answers[0].get("status") if result.answers and isinstance(result.answers[0], dict) else None
        if wanted and first != wanted:  # the builder learns that the status is wrong, not which one is right
            result.problems.append("the status that the app answered is not what these rules require")
            result.private.append(f"the first answer was {first}, expected {wanted}")
        # A record that goes through several states must do so in the expected order.
        for record, states in _states(check["expect"]["calls"]).items():
            order = [state for state, _ in states]
            seen = [state for state, _ in _states(result.actions, like=record).get(record, [])]
            rest = iter(seen)
            if len(order) > 1 and not (seen and seen[-1] == order[-1] and all(state in rest for state in order)):
                result.problems.append("the app set the states of one record in an order that these rules do not allow")
                result.private.append(f"expected the states {order}, found {seen}")


def _actions(store: Store) -> list[dict[str, Any]]:
    return [{"tool": r["tool"], "arguments": json.loads(r["arguments_json"])} for r in store.all(
        "SELECT tool, arguments_json FROM service_calls WHERE idempotency_key IS NOT NULL AND outcome='ok' ORDER BY call_id")]


def _core(actions: list[dict[str, Any]]) -> list[str]:
    """Actions without their wording."""
    return sorted(json.dumps([a["tool"], {k: v for k, v in a["arguments"].items() if not (isinstance(v, str) and " " in v)}],
                             sort_keys=True) for a in actions)


def _calls(actions: list[dict[str, Any]]) -> str:
    return "; ".join(f"{a['tool']}({json.dumps(a['arguments'], ensure_ascii=False)[:400]})" for a in actions) or "nothing"
