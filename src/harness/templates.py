"""From the examiner's template to a test, and what a test must cover.

The examiner writes what should happen: which bundle, which one-field changes, the customer's message with placeholders, the
readings, and the expected actions with amounts written as sums over placeholders. The harness writes every record. This
module refuses a template whose placeholders do not resolve inside its bundle, that writes a record value itself, whose
amounts are not positive or exceed what was paid, whose action the mold does not allow, or that cites a rule that does not
exist. The reason it gives is exact, because the examiner gets it back to correct the template.
"""

from __future__ import annotations

import math
import re
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from .approvals import convert
from .bundles import PLACEHOLDER, Bundle, BundleError, BundleSet, id_names, literal_values, nodes, paid, projected_lookups, render, scalars, vary
from .checks import AMOUNT, STATE, _approval_coverage, calculate, missing_required_states, money_tools, refuses
from .gateway import takes_key
from .identity import FREE_TEXT
from .mold import guards, state_values, stated_states

DEFAULT_NOW = "2027-03-10T12:00:00+00:00"
APPROVAL = "approval.decided"


def _text_of(result: Any) -> str | None:
    """The message of a person: the longest text of the answer."""
    texts = [v for _, v in scalars(result) if isinstance(v, str) and len(v.split()) > 2]
    return max(texts, key=len) if texts else None


def _replace_text(result: Any, old: str, new: str) -> None:
    for _, node in nodes(result):
        for key, value in node.items():
            if value == old:
                node[key] = new


def _calculated(value: Any, where: str) -> Any:
    if isinstance(value, dict):
        return {k: _calculated(v, f"{where}.{k}") for k, v in value.items()}
    if isinstance(value, list):
        return [_calculated(v, where) for v in value]
    if isinstance(value, str) and value.startswith("="):
        try:
            return calculate(value)
        except (ValueError, ArithmeticError) as error:
            raise BundleError(f"{where}: {error}") from None
    return value


def make_check(template: Any, *, bundles: BundleSet, mold: dict[str, Any], tools: dict[str, dict[str, Any]],
               samples: list[dict[str, Any]], about: str) -> dict[str, Any]:
    """The test for one template, or a BundleError that says exactly what is wrong. Builtin checks pass through."""
    if not isinstance(template, dict):
        raise BundleError("every check must be an object")
    if template.get("builtin") and not (isinstance(template.get("expect"), dict) and template["expect"].get("calls")):
        return {k: template[k] for k in ("title", "rules", "builtin") if k in template}
    known = {r["id"] for r in mold["rules"]}
    rules = template.get("rules")
    if not isinstance(rules, list) or not rules or not all(isinstance(r, str) for r in rules):
        raise BundleError('"rules" must list the ids of the rules that decide this check')
    if missing := [r for r in rules if r not in known]:
        raise BundleError(f"the cited rule {missing[0]} does not exist; the rules are {sorted(known)}")
    bundle = bundles.get(template.get("bundle"))
    if bundle is None:
        raise BundleError(f'"bundle" must be one of {[b.id for b in bundles.bundles]}, not {template.get("bundle")!r}')
    names = id_names(tools, mold)
    body = {k: template.get(k) for k in ("message", "reading", "deliveries", "expect", "vary")}
    if written := literal_values(body, bundle):
        raise BundleError(f"you wrote the record value {written[0]!r} yourself; the harness supplies record values, "
                          f"so write a placeholder such as {{{_example(bundle, written[0])}}} instead")
    varied, changes = vary(bundle, template.get("vary"), samples, tools, names)
    used: set[str] = set()
    anchor = varied.anchor
    world = [{"tool": u.tool, "args": deepcopy(u.args), "result": deepcopy(u.result)} for u in varied.units]
    if template.get("message") is not None:
        old = _text_of(anchor.result)
        if old is None:
            raise BundleError("the record of this bundle holds no message text, so there is no message to write")
        message = render(template["message"], varied, used)
        if not isinstance(message, str) or not message.strip():
            raise BundleError("message must be text")
        _replace_text(world[varied.units.index(anchor)]["result"], old, message)
    world.extend(projected_lookups(varied, tools, samples))
    deliveries = _deliveries(template.get("deliveries"), bundle, varied, used)
    reading = render(template.get("reading") or {}, varied, used)
    expect = _calculated(render(template.get("expect") or {}, varied, used), "expect")
    for decision in deliveries:
        decision["payload"] = _calculated(decision["payload"], "deliveries")
    check = {"title": str(template.get("title") or "check")[:120], "rules": rules, "reading": reading, "world": world,
             "deliveries": deliveries, "expect": expect, "bundle": bundle.id, "variants": changes}
    _amounts(check, varied)
    _allowed(check, mold, tools)
    return check


def _example(bundle: Bundle, value: str) -> str:
    for unit in bundle.mine:
        for path, found in scalars(unit.result):
            if str(found).casefold() == value:
                return f"{unit.slot}.{'.'.join(path)}"
    return "record.field"


def _deliveries(given: Any, bundle: Bundle, varied: Bundle, used: set[str]) -> list[dict[str, Any]]:
    if given in (None, []):
        given = [{}]
    if not isinstance(given, list) or not all(isinstance(d, dict) for d in given):
        raise BundleError("deliveries must be a list of events")
    found = []
    for number, event in enumerate(given, 1):
        event = render(deepcopy(event), varied, used)
        if number == 1:
            kind = event.get("kind") or bundle.kinds[0]
            if kind not in bundle.kinds:
                raise BundleError(f"the first event must be one of {bundle.kinds}: it is the event that the record of this bundle belongs to")
            payload = event.get("payload") or {}
            if not isinstance(payload, dict) or any(k in payload and payload[k] != v for k, v in bundle.payload.items()):
                raise BundleError(f"the first event is about {bundle.payload}; leave its payload to the harness")
            found.append({"kind": kind, "now": event.get("now") or DEFAULT_NOW, "payload": {**payload, **deepcopy(bundle.payload)}})
        else:
            if not event.get("kind") or not isinstance(event.get("payload"), dict):
                raise BundleError(f"event {number} needs a kind and a payload")
            found.append(event)
    return found


def _amounts(check: dict[str, Any], varied: Bundle) -> None:
    """Amounts are positive, and no payment is above what the sender paid."""
    ceiling = paid(varied)
    places = [(f"{c.get('tool')}.{k}", c["args"], k)
              for c in check["expect"].get("calls") or [] if isinstance(c, dict)
              for k in (c.get("args") or {}) if AMOUNT.search(k)]
    places += [(f"decision {k}", d["payload"], k) for d in check["deliveries"][1:]
               if d.get("kind") == APPROVAL for k in d["payload"] if AMOUNT.search(k)]
    for where, container, key in places:
        value = container[key]
        if isinstance(value, str) and re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", value):
            value = float(value) if "." in value else int(value)
        if type(value) not in (int, float) or isinstance(value, float) and not math.isfinite(value):
            raise BundleError(f"{where} must be a number or a sum over placeholders, not {value!r}")
        if value <= 0:
            raise BundleError(f"{where} = {value} is not positive; a result of zero or less means that no payment is made")
        if ceiling is not None and value > ceiling:
            raise BundleError(f"{where} = {value} is above the {ceiling} that the sender paid, according to their records")
        container[key] = value


def _allowed(check: dict[str, Any], mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> None:
    """The mold decides what is allowed. A status that a rule of the client asks for cannot be forbidden everywhere."""
    wanted = set().union(*(stated_states(r["text"], positive_only=True) for r in mold["rules"])) & state_values(tools)
    for name in (check["expect"].get("never") or []):
        schema = tools.get(name)
        if wanted and schema and takes_key(schema) and any(STATE.search(f) for f in schema["input_schema"].get("properties") or {}):
            asked = next((r["id"] for r in mold["rules"] if stated_states(r["text"], positive_only=True) & wanted), "a rule")
            raise BundleError(f"{name} cannot be forbidden at every event: {asked} asks the product to set a status ({sorted(wanted)}). "
                              'Forbid it at one event with "never_at" and cite the rule that forbids it there')


# --- what a rule needs ------------------------------------------------------------------------------------------------------


def guard_items(mold: dict[str, Any], rule: str) -> list[tuple[dict[str, Any], list[str]]]:
    """For each guard that names this rule: the approval behaviours that its rules must show between them."""
    out = []
    for g in mold.get("guards") or []:
        if rule in (g.get("rules") or []) and g.get("approval_tool"):
            tool = g["approval_tool"]
            out.append((g, [f"request {tool}", f"{tool} decision approved", f"{tool} decision rejected"]))
    return out


def essential(mold: dict[str, Any], rule: str) -> list[str]:
    """The behaviours that this rule must have a valid test for: it applies, and where it belongs to an approval guard, the
    request and both decisions."""
    return ["applies", *(item for _, items in guard_items(mold, rule) for item in items)]


def _in(unit: Any, other: Any, amount: Any) -> Any:
    """This amount in the unit of the other service. Where discovery wrote no units down, both count alike."""
    return amount if unit is None and other is None else convert(amount, unit, other)


def _unpaid(check: Any, mold: dict[str, Any]) -> tuple[Any, dict[str, Any], Any] | None:
    """The one expected payment of this check that needs an approval, with its guard and its amount."""
    calls = ((check.get("expect") or {}).get("calls") or []) if isinstance(check, dict) and isinstance(check.get("expect"), dict) else []
    found = []
    for g in guards(mold):
        for call in calls:
            if isinstance(call, dict) and call.get("tool") == g.tool and g.approval_tool and g.amount_field and not g.unless and isinstance(call.get("args"), dict):
                amount = calculate(call["args"].get(g.amount_field))
                if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount > 0 and (g.limit is None or amount > g.limit):
                    found.append((g, call, amount))
    return found[0] if len(found) == 1 else None


def _decision(check: dict[str, Any], answer: str, amount: Any) -> dict[str, Any]:
    at = datetime.fromisoformat(str(check["deliveries"][0]["now"]).replace("Z", "+00:00")) + timedelta(hours=1)
    return {"kind": "approval.decided", "now": at.isoformat(), "payload": {
        "approval_id": "$approval_1", "decision": answer, "amount": amount, "by": "someone", "event_id": "ev-1"}}


def complete_approval(check: Any, mold: dict[str, Any]) -> Any:
    """A check that expects a payment at once, although the mold lets nobody pay it without an approval, gets the two steps that the mold demands:
    the request at the first event and the payment at the decision. What is paid, and why, stays the examiner's own statement."""
    try:
        if not (found := _unpaid(check, mold)) or len(check.get("deliveries") or []) != 1:
            return check
        guard, payment, amount = found
        calls = check["expect"]["calls"]
        asks, calls = [c for c in calls if c.get("tool") == guard.approval_tool], [c for c in calls if c.get("tool") != guard.approval_tool]
        if len(asks) > 1 or (asked := _in(guard.unit, guard.approval_unit, amount)) is None:
            return check
        ask = (asks or [{"tool": guard.approval_tool, "args": {guard.approval_amount_field: asked} if guard.approval_amount_field else {}}])[0] | {"event": 1}
        never = [t for t in check["expect"].get("never") or [] if t != guard.approval_tool]
        return check | {"deliveries": [*check["deliveries"], _decision(check, "approved", asked)], "approval_steps": "added by the harness",
                        "expect": check["expect"] | {"calls": [ask, *(c | {"event": 2} for c in calls)], "never": never, "status": "deferred"}}
    except (KeyError, TypeError, ValueError, AttributeError):
        return check  # the validation says what is wrong with it


def tidy(check: Any, mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> Any:
    """What the harness knows better than the examiner: a changing service answers by itself, an approval request goes where the guard says, and
    nobody compares the wording of a free text. Then the approval steps that the mold demands."""
    try:
        expect = check["expect"]
        if check.get("builtin") and check.get("deliveries") and expect.get("calls"):  # a complete situation is judged as one
            check = {k: v for k, v in check.items() if k != "builtin"}
        routes = {g.approval_tool: g.approval_route or {} for g in guards(mold) if g.approval_tool}
        calls = []
        for call in expect.get("calls") or []:
            fields = (tools.get(call.get("tool")) or {}).get("input_schema", {}).get("properties") or {}
            args = {k: v for k, v in (call.get("args") or {}).items() if not (FREE_TEXT.search(k) and isinstance(v, str) and "enum" not in fields.get(k, {}))}
            calls.append(call | {"args": args | {k: v for k, v in routes.get(call.get("tool"), {}).items() if k in args}})
        world = [w for w in check.get("world") or [] if not (w.get("tool") in tools and takes_key(tools[w["tool"]]) and "error" not in w)]
        if calls:  # the examiner refuses the very call that it wants last: nothing is expected after the refusal, so the refusal is the slip
            world = [w for w in world if not (refuses(w, calls[-1]) and not any(refuses(w, c) for c in calls[:-1]))]
        return complete_approval(check | {"world": world, "expect": expect | {"calls": calls}}, mold)
    except (KeyError, TypeError, AttributeError):
        return check


def state_calls(mold: dict[str, Any], tools: dict[str, dict[str, Any]], rule: str, checks: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """The calls that show a state which this rule demands and no check shows yet: the service, the state, and the ids that it needs by name."""
    found = []
    for state in missing_required_states(mold, tools, rule, checks):
        for name, tool in tools.items():
            schema = tool["input_schema"]
            fields = schema.get("properties") or {}
            field = next((f for f, s in fields.items() if STATE.search(f) and isinstance(s, dict) and state in [str(v).casefold() for v in s.get("enum") or []]), None)
            if field and takes_key(tool):
                found.append({"tool": name, "args": {f: f"<{f}>" for f in schema.get("required") or [] if f not in (field, "idempotency_key")} | {field: state}})
    return found


def show_state(check: Any, mold: dict[str, Any], tools: dict[str, dict[str, Any]], rule: str) -> Any:
    """The last resort for a rule that demands a state: a check in which a yes_no fact is true and that names this rule first also expects that state. The
    rule's own words demand it, so this asks more of the product, never less, and the result passes the same validation."""
    try:
        wanted = state_calls(mold, tools, rule, [check])
        yes = {r["name"] for r in mold["readings"] if r.get("type") == "yes_no"}
        payload = check["deliveries"][0]["payload"]
        if len(wanted) != 1 or check["rules"][0] != rule or not any((check.get("reading") or {}).get(n) is True for n in yes):
            return check
        args = {k: payload[k] if v == f"<{k}>" else v for k, v in wanted[0]["args"].items()}
        text = next(r["text"] for r in mold["rules"] if r["id"] == rule)
        return check | {"expect": check["expect"] | {"calls": [*(check["expect"].get("calls") or []), {
            "tool": wanted[0]["tool"], "args": args, "event": 1, "demanded_by": text}]}, "state_step": "added by the harness"}
    except (KeyError, TypeError, IndexError, AttributeError, StopIteration):
        return check


def _place(check: dict[str, Any], mold: dict[str, Any]) -> dict[str, set[str]]:
    """On which side of each approval limit the expected amounts of this check lie. The limit itself is the last amount that is free."""
    found: dict[str, set[str]] = {}
    for g in guards(mold):
        if g.limit is None or not g.amount_field:
            continue
        for call in (check.get("expect") or {}).get("calls") or []:
            args = call.get("args") or {}
            amount = args.get(g.amount_field) if call.get("tool") == g.tool else _in(
                g.approval_unit, g.unit, args[g.approval_amount_field]) if call.get("tool") == g.approval_tool and args.get(g.approval_amount_field) is not None else None
            amount = calculate(amount) if amount is not None else None
            if isinstance(amount, (int, float)) and not isinstance(amount, bool):
                found.setdefault(g.tool, set()).add("within the limit" if amount <= g.limit else "the first amount above the limit" if amount <= g.limit + 1 else "above the limit")
    return found


def drift(old: dict[str, Any], new: dict[str, Any], mold: dict[str, Any]) -> str | None:
    """Why a corrected check no longer tests what the old one tested. Records and results may be corrected, the side of the limit may not."""
    before, after = _place(old, mold), _place(new, mold)
    ruled = {g["tool"] for g in mold.get("guards") or [] if set(map(str, g.get("rules") or [])) & set(old.get("rules") or [])}
    for tool, side in before.items():
        if after.get(tool, set()) != side and (tool in after or tool in ruled):
            return (f"this check tests {tool} with an amount {' and '.join(sorted(side))}. The corrected check must test the same situation"
                    + (f", not one {' and '.join(sorted(after[tool]))}" if tool in after else " and still expect what happens to the money") + ". Keep that amount and correct the rest")
    return None


def approval_siblings(check: dict[str, Any], mold: dict[str, Any]) -> list[dict[str, Any]]:
    """The same situation with the decision that this check does not show. Only for one request, at the first event."""
    if check.get("builtin") or not check.get("deliveries"):
        return []
    calls, out = check["expect"]["calls"], []
    named = {g["tool"]: set(g.get("rules") or []) for g in mold.get("guards") or []}
    for g in guards(mold):
        asks = [c for c in calls if g.approval_tool and c["tool"] == g.approval_tool]
        paid = [c for c in calls if c["tool"] == g.tool]
        if len(asks) != 1 or asks[0].get("event") not in (None, 1) or len(paid) > 1 or not (paid or named.get(g.tool, set()) & set(check["rules"])):
            continue
        amount = asks[0]["args"].get(g.approval_amount_field) if g.approval_amount_field else None
        if amount is None and paid:
            amount = _in(g.unit, g.approval_unit, paid[0]["args"].get(g.amount_field))
        pays = _in(g.approval_unit, g.unit, amount) if amount is not None else None
        if pays is None:
            continue
        first = [c | {"event": 1} for c in calls if c in asks or c.get("event") == 1]
        base = {k: deepcopy(v) for k, v in check.items() if k not in ("id", "template", "not_demanded", "removed_prohibitions")}
        for answer in ("approved", "rejected"):
            payment = paid or [{"tool": g.tool, "args": {g.amount_field: pays}}]
            out.append(base | {"title": f"{check.get('title')}, {answer}", "approval_steps": "added by the harness",
                               "deliveries": [deepcopy(check["deliveries"][0]), _decision(check, answer, amount)], "expect": {
                                   "calls": deepcopy(first + ([c | {"event": 2} for c in payment] if answer == "approved" else [])),
                                   "never": [g.tool] if answer == "rejected" else [], "status": "deferred"}})
    return out


def uncovered(mold: dict[str, Any], tools: dict[str, dict[str, Any]], checks: dict[str, list[dict[str, Any]]]) -> dict[str, list[str]]:
    """For each rule: the essential behaviours that no valid test shows. Only rules with something missing are listed."""
    approvers = {g.get("approval_tool") for g in mold.get("guards") or []} - {None}
    money = money_tools(tools, mold)
    everything = [c for group in checks.values() for c in group]
    missing: dict[str, list[str]] = {}
    for rule in mold["rules"]:
        rid = rule["id"]
        lost = []
        if not any(rid in c.get("rules", []) for c in everything):
            lost.append("applies")
        for guard, items in guard_items(mold, rid):
            siblings = set(guard.get("rules") or [])
            shown = set().union(set(), *(_approval_coverage(c, about, approvers, tools, money)
                                         for c in everything if not c.get("builtin") for about in siblings & set(c["rules"])))
            lost += [item for item in items if item not in shown]
        if lost:
            missing[rid] = lost
    return missing
