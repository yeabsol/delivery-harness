"""From the examiner's template to a test, and what a test must cover.

The examiner writes what should happen: which bundle, which one-field changes, the customer's message with placeholders, the
readings, and the expected actions with amounts written as sums over placeholders. The harness writes every record. This
module refuses a template whose placeholders do not resolve inside its bundle, that writes a record value itself, whose
amounts are not positive or exceed what was paid, whose action the mold does not allow, or that cites a rule that does not
exist. The reason it gives is exact, because the examiner gets it back to correct the template.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any

from .bundles import PLACEHOLDER, Bundle, BundleError, BundleSet, id_names, literal_values, nodes, paid, projected_lookups, render, scalars, vary
from .checks import AMOUNT, STATE, _approval_coverage, calculate, money_tools
from .gateway import takes_key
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
    if template.get("builtin"):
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
    world = [{"tool": u.tool, "args": copy.deepcopy(u.args), "result": copy.deepcopy(u.result)} for u in varied.units]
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
        event = render(copy.deepcopy(event), varied, used)
        if number == 1:
            kind = event.get("kind") or bundle.kinds[0]
            if kind not in bundle.kinds:
                raise BundleError(f"the first event must be one of {bundle.kinds}: it is the event that the record of this bundle belongs to")
            payload = event.get("payload") or {}
            if not isinstance(payload, dict) or any(k in payload and payload[k] != v for k, v in bundle.payload.items()):
                raise BundleError(f"the first event is about {bundle.payload}; leave its payload to the harness")
            found.append({"kind": kind, "now": event.get("now") or DEFAULT_NOW, "payload": {**payload, **copy.deepcopy(bundle.payload)}})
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
