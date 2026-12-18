"""The mold: the versioned description that a product is built from. Code is made from it, never the other way round.

Every rule names its source and the reason for it. Where nobody answered, the harness decides, and the rule says so:
its source is `default`. The shape is the same for every client.
"""

from __future__ import annotations

import json
import re
from collections.abc import Set
from dataclasses import dataclass
from typing import Any

from .approvals import check_approvals, speaks_of_approval  # noqa: F401  (the second one is used from here)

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
    currency: str | None = None  # of the limit; needed where a payment names its own currency
    per: str | None = None  # the record whose payments are added up before they are compared with the limit: an argument, an event field, or "case"
    unless: tuple[dict[str, Any], ...] = ()  # facts that the harness checks itself; only if all hold, no approval is needed
    unit: Any = None  # (small unit such as cents?, currency) of its amounts; "unknown": discovery could not settle it; None: from before this field
    approval_unit: Any = None  # the same for the amount in the approval request
    approval_route: Any = None  # where the client wants to be asked, such as {"channel": "refund-approvals"}; the gateway sends exactly this
    approvers: Any = None  # the people who may approve, as [{"id", "name", "role"}]; None: the client named nobody


SHAPE = """{
 "purpose": "what the product does, in one or two sentences",
 "success": [{"measure": "...", "target": "...", "source": "Q3"}],
 "events": [{"kind": "exact delivery kind", "means": "...", "payload": {"field": "meaning"}, "product_must": "..."}],
 "rules": [{"id": "R1", "kind": "decision|money|safety|communication|operation",
            "text": "one exact rule: limits with their unit and whether the limit itself is included, rounding, order of steps",
            "source": {"type": "person|document|request|default", "ref": "Q4 | document name | request", "reason": "why this rule is in the product"}}],
 "precedence": ["R11 before every other rule, because ..."],
 "order": ["every rule id exactly once; when applicable rules conflict, the earlier one decides"],
 "order_defaults": [{"first": "R11", "then": "R3", "reason": "nobody said which of the two decides; this is the careful order"}],
 "readings": [{"name": "snake_case", "type": "choice|yes_no|text|number|list", "choices": ["only for choice"],
               "question": "the exact question that a reader answers from the person's free text"}],
 "services": [{"tool": "exact tool name", "use": "when and for what"}],
 "guards": [{"tool": "tool that moves money", "amount_field": "its amount argument", "limit": 0,
             "approval_tool": "tool that asks for approval", "approval_amount_field": "its amount argument",
             "approval_route": {"channel": "each argument with which that tool says where or whom to ask, with the client's own value, without #"},
             "currency": "code of the limit's currency, such as USD, or null", "per": null or the id field whose payments the rule adds up, such as "order_id",
             "unless": [only for a conditional exemption, with limit null: {"tool": "reading service", "args": {"its argument": "argument of the payment"},
                         "field": "field.of.its.answer", "is": the exact value that frees the payment}],
             "rules": ["ids of every rule about this approval"]}],
 "no_approval": [{"tool": "tool that moves money and never needs an approval", "rules": ["id of the confirmed rule that says so"]}],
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


def check_mold(mold: Any, tools: dict[str, dict[str, Any]], answers: int | Set[int], documents: set[str], *, whole: bool = True,
               texts: dict[str, str] | None = None) -> dict[str, Any]:
    """Raises ValueError with everything that is wrong, so a model can correct it in one go. `whole=False`: some of the rules only.
    `answers`: the numbers of the questions that got a usable answer, or how many there are if all did.
    `texts`: the client's own words by name (Q4, a document, request), which must state an approval limit that a rule takes from them."""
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
            problems += check_approvals(mold, tools, texts)
    if problems:
        raise ValueError("; ".join(problems[:15]))
    return mold


_TRANSITION = re.compile(
    r"(?:^|[,;:.!?]\s*|\b(?:and|then|must|should)\s+)"
    r"(?P<negative>(?:never|not|do not|don't)\s+)?(?:set|mark|move|put|leave|keep|change)\b"
    r"[^.;!?]{1,100}?\b(?:to|as|in|at)\s+[\"'`]?(?P<state>[\w-]+)", re.I)


def state_values(tools: dict[str, Any]) -> set[str]:
    return {value.casefold() for tool in tools.values()
            if "idempotency_key" in (fields := (tool.get("input_schema") or {}).get("properties") or {})
            for name, schema in fields.items() if re.search(r"status|state|stage", name, re.I) and isinstance(schema, dict)
            for value in schema.get("enum") or [] if isinstance(value, str)}


def stated_states(text: str, *, positive_only: bool = False) -> set[str]:
    return {match["state"].casefold() for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
            if not sentence.rstrip().endswith("?") for match in _TRANSITION.finditer(sentence)
            if not positive_only or match["negative"] is None}


def preserve_transitions(mold: dict[str, Any], tools: dict[str, Any], texts: dict[str, str], documents: set[str]) -> dict[str, Any]:
    """Carry explicit, schema-recognized state instructions verbatim, with their source and condition."""
    states = state_values(tools)
    if not states:
        return mold
    rules, order = list(mold["rules"]), list(mold["order"])
    known = [" ".join(rule["text"].casefold().split()) for rule in rules if rule["source"]["type"] != "default"]
    for ref, text in texts.items():
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            quote = " ".join(sentence.split())
            wording = quote.casefold().rstrip(".!?")
            if not (stated_states(quote) & states):
                continue
            if any(wording in existing for existing in known):
                continue
            index = len(order) + 1
            while (rule_id := f"R_STATE_{index}") in order:
                index += 1
            source = "request" if ref == "request" else "document" if ref in documents else "person"
            rules.append({"id": rule_id, "kind": "operation", "text": quote,
                          "source": {"type": source, "ref": ref, "reason": "Explicit client instruction for a service state"}})
            order.append(rule_id)
            known.append(wording)
    return mold | {"rules": rules, "order": order}


def guards(mold: dict[str, Any]) -> list[Guard]:
    return [Guard(g["tool"], g.get("amount_field"), g.get("limit"), g.get("approval_tool"), g.get("approval_amount_field"),
                  g.get("currency"), g.get("per"), tuple(g.get("unless") or ()), g.get("unit"),
                  g.get("approval_unit"), g.get("approval_route"), g.get("approvers")) for g in mold["guards"]]


def free(mold: dict[str, Any]) -> frozenset[str]:
    """The tools that move money and that a confirmed rule lets through without an approval."""
    return frozenset(str(e["tool"]) for e in mold.get("no_approval") or () if isinstance(e, dict) and e.get("tool"))


def keeps(mold: dict[str, Any]) -> frozenset[str] | None:
    """The versions whose open cases keep their own approval terms. None: nobody said otherwise, so all of them."""
    return None if mold.get("keeps_terms_of") is None else frozenset(map(str, mold["keeps_terms_of"]))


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
        lines += ["", "When applicable rules conflict, the earlier one decides. Independent requirements still apply: " + ", ".join(mold["order"]) + "."]
    lines += table("Order chosen by the harness, not confirmed by the client", ["First", "Then", "Reason"],
                   [[d["first"], d["then"], d["reason"]] for d in mold.get("order_defaults") or []])
    lines += table("What is read from free text", ["Fact", "Type", "Question"],
                   [[r["name"], ", ".join(map(str, r["choices"])) if r["type"] == "choice" else r["type"], r["question"]] for r in mold["readings"]])
    lines += table("Events", ["Kind", "Meaning", "What the product must do"],
                   [[e.get("kind"), e.get("means", ""), e.get("product_must", "")] for e in mold["events"]])
    lines += table("Services", ["Tool", "Use"], [[s["tool"], s.get("use", "")] for s in mold["services"]])
    lines += table("Approval limits enforced by the gateway", ["Tool", "Amount", "Above", "Approval by", "Asked in", "Who may approve"],
                   [[g["tool"], g.get("amount_field") or "every use", ("every use, unless " + json.dumps(g["unless"]) if g.get("unless") else "NOT SETTLED: every use") if g.get("limit") is None else
                    f"{g['limit']}{' ' + g['currency'] if g.get('currency') else ''}{' for each ' + g['per'] if g.get('per') else ''}",
                    g.get("approval_tool") or "a person, outside the product", ", ".join(f"{k} {v}" for k, v in (g.get("approval_route") or {}).items()),
                    ", ".join(str(p.get("name") or p.get("id")) for p in g.get("approvers") or []) or "not named by the client"] for g in mold["guards"]])
    lines += table("Success", ["Measure", "Target", "Source"],
                   [[s.get("measure"), s.get("target"), s.get("source", "")] for s in mold.get("success", [])])
    lines += table("Decisions", ["Decision", "Reason", "Source"],
                   [[d.get("decision"), d.get("reason"), d.get("source", "")] for d in mold.get("decisions", [])])
    if mold.get("open_points"):
        lines += ["", "## To confirm with the client", "", *(f"- {p}" for p in mold["open_points"])]
    if mold.get("history"):
        lines += table("Versions", ["Version", "Order", "What changed"], [[h["version"], h["order_id"], h["change"]] for h in mold["history"]])
    return "\n".join(lines) + "\n"
