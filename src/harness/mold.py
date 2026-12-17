"""The mold: the versioned description that a product is built from. Code is made from it, never the other way round.

Every rule names its source and the reason for it. Where nobody answered, the harness decides, and the rule says so:
its source is `default`. The shape is the same for every client.
"""

from __future__ import annotations

import math
import re
from collections.abc import Set
from dataclasses import dataclass
from typing import Any

FORMAT = 1
KINDS = ("decision", "money", "safety", "communication", "operation")
SOURCES = ("person", "document", "request", "default")
READING_TYPES = ("choice", "yes_no", "text", "number", "list")


@dataclass(frozen=True)
class Guard:
    """An amount above `limit` needs an approval. The gateway enforces it, whatever the app does.
    `limit` None: the terms are not settled, so every use needs one. `approval_tool` None: nobody can be asked through a service,
    so the gateway never lets the action through and the case goes to a person."""

    tool: str
    amount_field: str | None
    limit: float | None
    approval_tool: str | None
    approval_amount_field: str | None


SHAPE = """{
 "purpose": "what the product does, in one or two sentences",
 "success": [{"measure": "...", "target": "...", "source": "Q3"}],
 "events": [{"kind": "exact delivery kind", "means": "...", "payload": {"field": "meaning"}, "product_must": "..."}],
 "rules": [{"id": "R1", "kind": "decision|money|safety|communication|operation",
            "text": "one exact rule: limits with their unit and whether the limit itself is included, rounding, order of steps",
            "source": {"type": "person|document|request|default", "ref": "Q4 | document name | request", "reason": "why this rule is in the product"}}],
 "precedence": ["R11 before every other rule, because ..."],
 "order": ["every rule id exactly once; when two rules apply to one case, the earlier one decides"],
 "order_defaults": [{"first": "R11", "then": "R3", "reason": "nobody said which of the two decides; this is the careful order"}],
 "readings": [{"name": "snake_case", "type": "choice|yes_no|text|number|list", "choices": ["only for choice"],
               "question": "the exact question that a reader answers from the person's free text"}],
 "services": [{"tool": "exact tool name", "use": "when and for what"}],
 "guards": [{"tool": "tool that moves money", "amount_field": "its amount argument", "limit": 0,
             "approval_tool": "tool that asks for approval", "approval_amount_field": "its amount argument",
             "rules": ["ids of every rule about this approval"]}],
 "decisions": [{"decision": "a design choice", "reason": "...", "source": "Q2"}],
 "open_points": ["what the client should confirm"]
}"""


def check_order(mold: dict[str, Any]) -> list[str]:
    """Every pair of rules needs a stated priority. Where the client gave none, the mold records a default with its reason."""
    ids, order, problems = [str(r.get("id")) for r in mold["rules"]], mold.get("order"), []
    if not isinstance(order, list) or sorted(map(str, order)) != sorted(ids):
        return [f"order must hold each of these rule ids exactly once, the rule that decides first at the top: {ids}"]
    for pair in mold.get("order_defaults") or []:
        first, then = (str(pair.get(k)) for k in ("first", "then")) if isinstance(pair, dict) else ("", "")
        if first not in order or then not in order or not pair.get("reason"):
            problems.append("order_defaults: each entry needs first, then (two rule ids) and a reason")
        elif order.index(first) > order.index(then):
            problems.append(f"order_defaults puts {first} before {then}, but order does not")
    return problems


_APPROVAL = r"approv\w*|sign(?:s|ed|ing)?[- ]?off|authori[sz]\w*|permission|go-ahead|green light"
_BOSS = r"\b(?:manager|supervisor|finance|boss|owner|director|accounting|head of \w+)\b[^.;]*\b(?:ok|okay|okays|agrees?|confirms?|decides?|says yes)\b"
# Only a clause that clearly says that none is needed is free. "Never pay without approval" is a demand, not an exemption.
_FREE = re.compile(rf"\b(?:no|without|(?:do|does|did)(?: not|n't) (?:need|require)|needs? no|requires? no)\b[^.;,]*(?:{_APPROVAL})|"
                   rf"(?:{_APPROVAL})[^.;,]*\b(?:not|never|isn't|aren't)\b[^.;,]*\b(?:need|requir|necessary)", re.I)
_DEMAND = re.compile(rf"\b(?:never|not|no one|nobody|nothing|no \w+|cannot|can't|only|don't|doesn't)\b[^.;]*\bwithout\b[^.;]*(?:{_APPROVAL})", re.I)


_AMOUNT = re.compile(r"amount|cents|price|total", re.I)


def speaks_of_approval(text: str) -> bool:
    """Is this rule about an approval that somebody has to give? When in doubt, yes."""
    for clause in re.split(r"[;\n]|[.!?](?:\s|$)", text):
        if re.search(rf"\b(?:{_APPROVAL})\b|{_BOSS}", clause, re.I) and (_DEMAND.search(clause) or not _FREE.search(clause) or re.search(
                rf"\b(?:{_APPROVAL})\b", _FREE.sub(" ", clause), re.I)):
            return True
    return False


def _limit_is_stated(limit: float, text: str) -> bool:
    """Does the rule give this number, in the service's unit or in units of a hundred? "250 or more" counts 250 itself."""
    if limit == 0:
        return True  # the strictest limit needs no number
    for found in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        number = float(found.group().replace(",", ""))
        included = re.search(r"(?:at least|starting (?:at|from))\s*\W?\s*$", text[:found.start()], re.I) or re.match(
            r"\s*(?:[A-Za-z]+\s+){0,3}(?:or (?:more|above|over|higher)|and (?:above|up|more|over))\b", text[found.end():], re.I)
        if any((scaled - 1 <= limit < scaled) if included else limit == scaled for scaled in (number, number * 100)):
            return True
    return False


def check_approvals(mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> list[str]:
    """A policy that asks for an approval is enforced by a guard, or nothing is released. A rule in words only would leave the money to
    the generated code. Terms that the client did not confirm are not guessed: then every use waits for a person."""
    rules, problems, covered = {str(r.get("id")): r for r in mold["rules"]}, [], set()

    def changes(tool: Any) -> dict[str, Any] | None:
        fields = (tools.get(tool) or {}).get("input_schema", {}).get("properties") or {} if isinstance(tool, str) else {}
        return fields if "idempotency_key" in fields else None

    def numeric(schema: Any) -> bool:
        kinds = [schema.get("type"), *(s.get("type") for s in schema.get("anyOf") or [])] if isinstance(schema, dict) else []
        return not any(kinds) or bool({"integer", "number"} & {k for kind in kinds for k in (kind if isinstance(kind, list) else [kind])})

    for guard in mold["guards"]:
        name, limit, ask = guard.get("tool"), guard.get("limit"), guard.get("approval_tool")
        # A mold from before this field: the guard belongs to the confirmed rules that speak of an approval and give its limit.
        named = [str(r) for r in guard.get("rules") or []] if "rules" in guard else [
            r for r, rule in rules.items() if type(limit) in (int, float) and speaks_of_approval(str(rule.get("text")))
            and _limit_is_stated(limit, rule["text"])]
        covered |= set(named)
        own, asked = changes(name), changes(ask)
        if own is None:
            problems.append(f"guard: {name!r} is not a service that changes something")
            continue
        if ask is not None and (asked is None or ask == name):
            problems.append(f"guard of {name}: approval_tool {ask!r} must be another service that changes something, or null if there is none")
        for label, fields in (("amount_field", own), ("approval_amount_field", asked or {})):
            if guard.get(label) is not None and (guard[label] not in fields or not numeric(fields[guard[label]])):
                problems.append(f"guard of {name}: {guard[label]!r} is not a numeric argument; the arguments are {sorted(fields)}")
        if not named or (unknown := [r for r in named if r not in rules]):
            problems.append(f"guard of {name}: rules must name the rules about this approval" + (f"; there is no {unknown}" if named else ""))
            continue
        if own and guard.get("amount_field") is None and any(_AMOUNT.search(f) and numeric(s) for f, s in own.items()):
            problems.append(f"guard of {name}: name its amount argument in amount_field")
        if asked and guard.get("amount_field") and guard.get("approval_amount_field") is None and any(
                _AMOUNT.search(f) and numeric(s) for f, s in asked.items()):
            problems.append(f"guard of {name}: name the amount argument of {ask} in approval_amount_field")
        if limit is None:
            continue
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or limit < 0:
            problems.append(f"guard of {name}: limit must be a number in the service's own unit, or null when the terms are not settled")
        elif guard.get("amount_field") is None or ask is None or guard.get("approval_amount_field") is None:
            problems.append(f"guard of {name}: a limit needs amount_field, approval_tool and approval_amount_field; otherwise set it to null")
        elif not any(rules[r]["source"].get("type") != "default" and _limit_is_stated(limit, rules[r]["text"]) for r in named):
            problems.append(f"guard of {name}: no confirmed rule of {named} states the limit {limit}. If the client did not settle it, set limit to "
                            "null: then every use waits for a person's approval")
    if open_rules := [r for r, rule in rules.items() if r not in covered and speaks_of_approval(str(rule.get("text")))]:
        problems.append(f"rules {open_rules} speak of an approval, but no guard names them. Add a guard for each tool that they concern, with "
                        "limit null if the amount is not settled, and approval_tool null if no service can ask")
    return problems


def check_mold(mold: Any, tools: dict[str, dict[str, Any]], answers: int | Set[int], documents: set[str], *, whole: bool = True) -> dict[str, Any]:
    """Raises ValueError with everything that is wrong, so a model can correct it in one go. `whole=False`: some of the rules only.
    `answers`: the numbers of the questions that got a usable answer, or how many there are if all did."""
    usable = set(range(1, answers + 1)) if isinstance(answers, int) else set(answers)
    problems: list[str] = []

    def need(ok: Any, text: str) -> bool:
        if not ok:
            problems.append(text)
        return bool(ok)

    def fields(tool: str) -> dict[str, Any]:
        return (tools.get(tool) or {}).get("input_schema", {}).get("properties") or {}

    if not isinstance(mold, dict):
        raise ValueError("the mold must be a JSON object")
    for name, kind in (("purpose", str), ("rules", list), ("readings", list), ("services", list), ("guards", list), ("events", list)):
        need(isinstance(mold.get(name), kind), f"{name} is missing or has the wrong type")
    if problems:
        raise ValueError("; ".join(problems))
    seen: set[str] = set()
    need(mold["rules"], "there are no rules")
    for rule in mold["rules"]:
        label = str(rule.get("id"))
        need(re.fullmatch(r"[A-Z][A-Za-z0-9._-]{0,39}", label), f"rule id {label!r} is not short and simple, such as R1")
        need(label not in seen, f"rule id {label} is used twice")
        seen.add(label)
        need(rule.get("kind") in KINDS, f"{label}: kind must be one of {KINDS}")
        need(isinstance(rule.get("text"), str) and len(rule["text"]) > 10, f"{label}: text is missing")
        source = rule.get("source") if isinstance(rule.get("source"), dict) else {}
        need(source.get("type") in SOURCES, f"{label}: source.type must be one of {SOURCES}")
        need(source.get("reason"), f"{label}: source.reason is missing")
        for number in re.findall(r"Q(\d+)", str(source.get("ref"))):
            need(int(number) in usable, f"{label}: there is no answer Q{number} that could be used")
        if source.get("type") == "person":
            need(re.search(r"Q\d+", str(source.get("ref"))), f"{label}: a rule from a person must name the answer, such as Q4")
        if source.get("type") == "document":
            need(any(d in str(source.get("ref")) for d in documents), f"{label}: source.ref must name one of the documents {sorted(documents)}")
    for item in mold["readings"]:
        name = str(item.get("name"))
        need(re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name), f"reading {name!r} is not snake_case")
        need(item.get("type") in READING_TYPES, f"reading {name}: type must be one of {READING_TYPES}")
        need(item.get("type") != "choice" or len(item.get("choices") or []) > 1, f"reading {name}: choices are missing")
        need(item.get("question"), f"reading {name}: question is missing")
    for item in mold["services"]:
        need(item.get("tool") in tools, f"service {item.get('tool')!r} does not exist")
    for guard in mold["guards"]:
        for tool, amount in (("tool", "amount_field"), ("approval_tool", "approval_amount_field")):
            need(guard.get(amount) is None or guard.get(amount) in fields(str(guard.get(tool))),
                 f"guard: {guard.get(tool)!r} has no argument {guard.get(amount)!r}; its arguments are {sorted(fields(str(guard.get(tool))))}")
    for group in ("success", "decisions"):
        for item in mold.get(group) or []:
            for number in re.findall(r"Q(\d+)", str(item.get("source") if isinstance(item, dict) else "")):
                need(int(number) in usable, f"{group}: there is no answer Q{number} that could be used")
    if whole:
        problems += check_order(mold)
        if not problems:
            problems += check_approvals(mold, tools)
    if problems:
        raise ValueError("; ".join(problems[:15]))
    return mold


def guards(mold: dict[str, Any]) -> list[Guard]:
    return [Guard(g["tool"], g.get("amount_field"), g.get("limit"), g.get("approval_tool"), g.get("approval_amount_field"))
            for g in mold["guards"]]


def defaults(mold: dict[str, Any]) -> list[dict[str, Any]]:
    return [rule for rule in mold["rules"] if rule["source"]["type"] == "default"]


def render(mold: dict[str, Any]) -> str:
    """The mold for a person to read. `mold.json` is the one that counts."""
    def table(title: str, names: list[str], rows: list[list[Any]]) -> list[str]:
        clean = [[str(c).replace("|", "/").replace("\n", " ") for c in row] for row in rows]
        return ["", f"## {title}", "", "| " + " | ".join(names) + " |", "|" + "---|" * len(names),
                *("| " + " | ".join(row) + " |" for row in clean)] if rows else []

    def source(rule: dict[str, Any]) -> str:
        s = rule["source"]
        return "**DEFAULT, not confirmed by the client**" if s["type"] == "default" else f"{s['type']}: {s.get('ref', '')}"

    lines = [f"# Mold {mold['version']}: {mold['client']}", "", mold["purpose"], "",
             f"Made by order `{mold['order_id']}` in run `{mold['run_id']}`. Q numbers refer to `conversation.jsonl`."]
    lines += table("Rules", ["Id", "Kind", "Rule", "Source", "Reason"],
                   [[r["id"], r["kind"], r["text"], source(r), r["source"]["reason"]] for r in mold["rules"]])
    if mold.get("precedence"):
        lines += ["", "## Order of the rules", "", *(f"{i}. {p}" for i, p in enumerate(mold["precedence"], 1))]
    if mold.get("order"):
        lines += ["", "When two rules apply to one case, the earlier one decides: " + ", ".join(mold["order"]) + "."]
    lines += table("Order chosen by the harness, not confirmed by the client", ["First", "Then", "Reason"],
                   [[d["first"], d["then"], d["reason"]] for d in mold.get("order_defaults") or []])
    lines += table("What is read from free text", ["Fact", "Type", "Question"],
                   [[r["name"], ", ".join(map(str, r["choices"])) if r["type"] == "choice" else r["type"], r["question"]] for r in mold["readings"]])
    lines += table("Events", ["Kind", "Meaning", "What the product must do"],
                   [[e.get("kind"), e.get("means", ""), e.get("product_must", "")] for e in mold["events"]])
    lines += table("Services", ["Tool", "Use"], [[s["tool"], s.get("use", "")] for s in mold["services"]])
    lines += table("Approval limits enforced by the gateway", ["Tool", "Amount", "Above", "Approval by"],
                   [[g["tool"], g.get("amount_field") or "every use", "NOT SETTLED: every use" if g.get("limit") is None else g["limit"],
                    g.get("approval_tool") or "a person, outside the product"] for g in mold["guards"]])
    lines += table("Success", ["Measure", "Target", "Source"],
                   [[s.get("measure"), s.get("target"), s.get("source", "")] for s in mold.get("success", [])])
    lines += table("Decisions", ["Decision", "Reason", "Source"],
                   [[d.get("decision"), d.get("reason"), d.get("source", "")] for d in mold.get("decisions", [])])
    if mold.get("open_points"):
        lines += ["", "## To confirm with the client", "", *(f"- {p}" for p in mold["open_points"])]
    if mold.get("history"):
        lines += table("Versions", ["Version", "Order", "What changed"], [[h["version"], h["order_id"], h["change"]] for h in mold["history"]])
    return "\n".join(lines) + "\n"
