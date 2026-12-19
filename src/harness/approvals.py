"""Approval policy: which payments need an approval, from which amount, and what proves it.

The words of a rule never decide alone. Every service that moves money needs a decision in the mold: a guard, or a confirmed rule that no
approval is needed. A limit counts only if the tool, the amount, the unit and the source of the rule all agree. Whatever stays open is held:
every use of that service waits for a person.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

from .payments import AMOUNT, moves_money

_APPROVAL = r"approv\w*|sign(?:s|ed|ing)?[- ]?off|authori[sz]\w*|permission|go-ahead|green light"
_BOSS = r"\b(?:manager|supervisor|finance|boss|owner|director|accounting|head of \w+)\b[^.;]*\b(?:ok|okay|okays|agrees?|confirms?|decides?|says yes)\b"
# Only a clause that clearly says that none is needed is free. "Never pay without approval" is a demand, not an exemption.
_FREE = re.compile(rf"\b(?:no|without|(?:do|does|did)(?: not|n't) (?:need|require)|never (?:needs?|requires?)|needs? no|requires? no)\b[^.;,]*(?:{_APPROVAL})|"
                   rf"(?:{_APPROVAL})[^.;,]*\b(?:not|never|isn't|aren't)\b[^.;,]*\b(?:need|requir|necessary)", re.I)
_DEMAND = re.compile(rf"\b(?:never|not|no one|nobody|nothing|no \w+|cannot|can't|only|don't|doesn't)\b[^.;]*\bwithout\b[^.;]*(?:{_APPROVAL})", re.I)
_YES = re.compile(rf"{_APPROVAL}|{_BOSS}|\b(?:yes|ok|okay|consent|cleared|agree\w*|confirm\w*)\b", re.I)  # wider: it only ever confirms a limit
_CLAUSE = re.compile(r"[;\n]|[.!?](?:\s|$)")

_CODES = {"$": "USD", "us$": "USD", "usd": "USD", "us": "USD", "dollar": "USD", "dollars": "USD", "€": "EUR", "eur": "EUR", "euro": "EUR",
          "euros": "EUR", "£": "GBP", "gbp": "GBP", "pence": "GBP", "pound": "GBP", "pounds": "GBP", "birr": "ETB", "etb": "ETB"}
_WORD = r"(?:us |euro )?cents?|pence|minor units?|(?:us )?dollars?|euros?|pounds?|birr|usd|eur|gbp|etb"
_MONEY = re.compile(rf"(?P<before>us\$|[$€£]|\b(?:usd|eur|gbp|etb)\b)?\s*(?P<number>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d|[,.]\d)"
                    rf"(?:\s?(?P<times>[km])\b)?\s*(?P<after>(?:{_WORD})\b|[$€£])?", re.I)
_UNITS = re.compile(rf"us\$|[$€£]|(?<![a-z])(?:{_WORD})(?![a-z])", re.I)
_ABOVE = re.compile(r"(?:\b(?:above|over|more than|exceed(?:s|ing)?|beyond|(?:greater|higher|larger|bigger) than)|>)\s*(?:(?:the|a|an)\s+)?"
                    r"(?:(?:limit|amount|total|sum) of\s+)?$", re.I)
_FROM = re.compile(r"(?:\b(?:at least|from|starting (?:at|from)|(?:no|not) less than)|>=|≥)\s*$", re.I)
_UP_TO = re.compile(r"\b(?:up to|until|at most|(?:no|not) more than|no higher than)\s*$", re.I)
_BELOW = re.compile(r"\b(?:below|under|less than|smaller than)\s*$", re.I)
_OR_MORE = re.compile(r"\s*(?:\+|(?:or|and) (?:more|above|over|higher|up|upwards)\b)", re.I)
_OLD = re.compile(r"\b(?:no longer|not|instead of|rather than|formerly|previously|used to be)\s+(?:\w+\s+){0,2}$", re.I)
_NOT_MONEY = re.compile(r"\s*(?:(?:calendar |business )?(?:days?|weeks?|hours?|months?|years?|times?|items?|pieces?|people)\b|%|percent)", re.I)
# A limit for a week or a customer adds payments up. One limit per payment cannot keep that.
_ADDED_UP = re.compile(r"\b(?:per|a|an|each|every)\s+(?:\w+\s+)?(?:hour|day|week|month|quarter|year|customer|member|client|person)\b|"
                       r"\b(?:daily|weekly|monthly|yearly)\b", re.I)
# Payments of one case are added up by the gateway, if the rule says so and the case can be recognised.
_TOGETHER = re.compile(r"\b(?:cumulative\w*|combined|altogether|in total|(?:add|count)(?:s|ed)? (?:\w+ )?(?:up|together)|sum of)\b", re.I)
_EACH = re.compile(r"\b(?:per|each|every|(?:for|on|in|within|of|to) (?:one|the same|a single|any one))\s+(?:single\s+)?([a-z]+)\b|(?<=\d)\s*(?:\w+\s+)?an?\s+([a-z]+)\b", re.I)
_CASES = frozenset("case order ticket loan booking return claim message invoice rental subscription item line request reservation delivery parcel".split())
# What makes an exemption conditional. An amount is no condition: the limit covers it.
_IF = re.compile(rf"\b(?:if|when|whenever|unless|only|provided|as long as|once|after|before|until|where|who|whose|which|except\w*|should|having|with(?!out))\b|"
                 r"\bfor\s+(?!(?:(?:the|any|all|every|each|a|an|our|your|such|these|this|store|shop)\s+)*(?:refund|credit|charge|payout|payment|transfer|amount|discount|exchange|"
                 r"replacement|voucher|it\b|them\b|that\b|us\b|me\b|[$€£\d]))", re.I)
_IF_AMOUNT = re.compile(r"\b(?:if|when|where|as long as)\s+(?:(?:it|they|the|a|an|any|this|that|refunds?|credits?|payments?|amounts?|total|is|are|stays?)\s+)*"
                        r"(?=at most|up to|under|below|less|no more|not more|exactly|[$€£\d])", re.I)
_SMALLER = re.compile(r"\d|\b(?:below|under|smaller|less|lower|up to|small)\b", re.I)
_PLAIN = frozenset("a an any all every each always ever never no not none do does did need needs needed require requires required without the of for to in at is are be we i you "
                   "my our your approval approvals approve approved approving permission sign off signoff authorization authorisation go ahead green light store shop money amount amounts "
                   "size whatever regardless please made given issued issue give pay paid payment payments kind they it and or can may must us".split())
_LINKS = frozenset("if when unless provided as long has have had customer customers member members client clients person people record account order ticket status marked flagged "
                   "flag shown set that their his her its who whose with true false only".split())
_NEEDS = re.compile(rf"\b(?:needs?|requires?|must (?:have|get)|always)\b[^,]*(?:{_APPROVAL})", re.I)
_COMMON = frozenset("get set create issue make post send request add new payment payments pay order orders line item tool service".split())
_KINDS = re.compile(r"\b(?:refund|credit|charge|payout|reimburse|transfer|discount|exchange|replacement|purchase|invoice|voucher)", re.I)
CONFIRMED = ("person", "document", "request")
# How many digits follow the decimal point of a currency, where it is not two.
PLACES = dict.fromkeys(("JPY", "KRW", "VND", "CLP", "ISK", "UGX", "XAF", "XOF", "RWF"), 0) | dict.fromkeys(("KWD", "BHD", "OMR", "JOD", "TND", "IQD", "LYD"), 3)
Unit = tuple[bool, str | None]  # (the small unit, such as cents?, currency)


def speaks_of_approval(text: str) -> bool:
    """Is this rule about an approval that somebody has to give? When in doubt, yes."""
    for clause in _CLAUSE.split(text):
        if re.search(rf"\b(?:{_APPROVAL})\b|{_BOSS}", clause, re.I) and (_DEMAND.search(clause) or not _FREE.search(clause) or re.search(
                rf"\b(?:{_APPROVAL})\b", _FREE.sub(" ", clause), re.I)):
            return True
    return False


def _fields(tools: dict[str, Any], tool: Any) -> dict[str, Any] | None:
    """The arguments of a service that changes something; None for any other name."""
    fields = ((tools.get(tool) or {}).get("input_schema") or {}).get("properties") or {} if isinstance(tool, str) else {}
    return fields if "idempotency_key" in fields else None


def _numeric(schema: Any) -> bool:
    kinds = [schema.get("type"), *(s.get("type") for s in schema.get("anyOf") or [])] if isinstance(schema, dict) else []
    return not any(kinds) or bool({"integer", "number"} & {k for kind in kinds for k in (kind if isinstance(kind, list) else [kind])})


def _amount_field(tools: dict[str, Any], tool: Any) -> str | None:
    return next((f for f, s in (_fields(tools, tool) or {}).items() if AMOUNT.search(f) and _numeric(s)), None)


def paying(tools: dict[str, Any], guards: list[dict[str, Any]] = ()) -> list[str]:
    asks = {g.get("approval_tool") for g in guards}
    return sorted(n for n, t in tools.items() if n not in asks and moves_money(n, t))


# --- whose action ---------------------------------------------------------------------------------------------------------
def _action(tool: str) -> list[str]:
    """The words that tell this service from others: `payments_refund` -> refund."""
    words = [w for w in tool.lower().split("_") if w]
    return [w.rstrip("s") for w in (words[1:] or words) if w not in _COMMON and len(w) > 2] or [w.rstrip("s") for w in words[:1]]


def _spots(tool: str, text: str) -> list[int]:
    return [m.start() for w in _action(tool) for m in re.finditer(rf"\b{re.escape(w)}", text, re.I)]


def concerns(tool: str, text: str, others: list[str]) -> bool:
    """A rule that names other payments and not this one is not about this one. A rule that names none is about all."""
    return bool(_spots(tool, text)) or not (_KINDS.search(text) or any(_spots(o, text) for o in others if o != tool))


# --- amounts and units ----------------------------------------------------------------------------------------------------------
def _units(text: str) -> set[tuple[bool | None, str | None]]:
    """A code alone, such as USD, names the currency but not whether it is counted in dollars or cents."""
    return {(None if re.fullmatch(r"\s*(?:usd|eur|gbp|etb)\s*", m[0], re.I) else bool(re.search(r"cent|pence|minor", m[0], re.I)),
             next((_CODES[w] for w in re.findall(r"us\$|[$€£]|\w+", m[0].lower()) if w in _CODES), None)) for m in _UNITS.finditer(text)}


def _one(found: set[tuple[bool | None, str | None]]) -> Unit | None:
    """None if no unit is named, or two that contradict each other."""
    sizes, currencies = {small for small, _ in found if small is not None}, {c for _, c in found if c}
    return (next(iter(sizes), False), next(iter(currencies), None)) if found and len(sizes) <= 1 and len(currencies) <= 1 else None


def _currency_field(tools: dict[str, Any], tool: Any) -> str | None:
    return next((f for f in _fields(tools, tool) or {} if re.search(r"(?:^|_)currency(?:_code)?$", snake(f), re.I)), None)


def service_unit(tool: str, field: str | None, tools: dict[str, Any], told: list[str], explicit: bool = False) -> Unit | None:
    """The unit and the currency in which this service counts money: what its own argument says, then its description, then its neighbours, then
    the client. The closest source that says anything decides the unit, and the closest one that names a currency decides that. If the closest
    contradicts itself, or a bare code such as USD stands against cents elsewhere, nothing is settled. With `explicit`, a bare code alone settles
    nothing either: USD can be counted in dollars or in cents."""
    schema = (_fields(tools, tool) or {}).get(field or "")
    # Parenthetical examples of minor-unit names describe scale, not a fixed currency.
    argument = f"{snake(field or '').replace('_', ' ')} {(schema.get('description') or '') if isinstance(schema, dict) else ''}"
    argument = re.sub(r"\(\s*(?:pence\s*[,/]\s*cents?|cents?\s*[,/]\s*pence)\s*\)", "", argument, flags=re.I)
    neighbours = [str(t.get("description") or "") for n, t in tools.items() if n.split("_")[0] == tool.split("_")[0]]
    general = [c for text in told for c in _CLAUSE.split(text) if not re.search(r"\d", c)
               and re.search(r"\b(?:amounts?|everything|all|prices?|sums?|units?|values?|money)\b", c, re.I)]
    unit, sure, stated = None, False, False
    for texts in ([argument], [str((tools.get(tool) or {}).get("description") or "")], neighbours, general):
        if not (found := {u for t in texts for u in _units(t)}):
            continue
        one, exact = _one(found), any(size is not None for size, _ in found)
        if unit is None:
            if one is None:
                return None
            unit, sure = one, exact
        elif not sure and exact and (one is None or one[0]):
            return None
        elif unit[1] is None and one and one[1]:
            unit = unit[0], one[1]
        stated = stated or exact
    if unit and unit[1] is None:  # nobody near it names the currency: only if the client uses a single one everywhere is it that one
        every = {c for text in [*told, *(str(t.get("description") or "") for t in tools.values())] for _, c in _units(text) if c}
        unit = unit[0], next(iter(every)) if len(every) == 1 else None
    return unit if stated or not explicit else None


def approval_unit(ask: str, field: str | None, unit: Unit | None, tools: dict[str, Any], told: list[str]) -> Unit | None:
    """The unit of the amount in an approval request. A service that says nothing about it counts as the payment does only if everything that the
    client and the services say names one and the same unit."""
    if found := service_unit(ask, field, tools, told, explicit=True):
        return found[0], found[1] or (unit[1] if unit else None)
    if unit is None or service_unit(ask, field, tools, told) is not None:  # a bare code, which does not settle cents or dollars
        return None
    inputs = [f"{name.replace('_', ' ')} {schema.get('description') or ''}" for t in tools.values()
              for name, schema in ((t.get("input_schema") or {}).get("properties") or {}).items() if isinstance(schema, dict)]
    said = {u for text in [*(str(t.get("description") or "") for t in tools.values()), *inputs, *told] for u in _units(re.sub(r"[$€£]\s*\d[\d.,]*|\d[\d.,]*\s*(?:dollars|euros|pounds)", " ", text))}
    return unit if {small for small, _ in said if small is not None} == {unit[0]} and not {c for _, c in said if c} - {unit[1]} else None


def convert(amount: Any, source: Any, target: Any) -> int | float | None:
    """The same money in the unit of another service. None if that is not known, not the same currency, or not exact."""
    if not all(isinstance(u, (list, tuple)) and len(u) == 2 for u in (source, target)) or source[1] and target[1] and source[1] != target[1]:
        return None
    places, value = PLACES.get(source[1] or target[1], 2), Decimal(str(amount))
    minor = value if source[0] else value.scaleb(places)
    if minor != minor.to_integral_value():
        return None
    found = minor if target[0] else minor.scaleb(-places)
    return int(found) if found == found.to_integral_value() else float(found)


def note_units(mold: dict[str, Any], tools: dict[str, Any], texts: dict[str, str] | None = None) -> dict[str, Any]:
    """Writes down in which unit each guarded service and its approval service count money, while the client's own words are at hand."""
    told = [str(r.get("text")) for r in mold["rules"] if r["source"].get("type") in CONFIRMED] + list((texts or {}).values())

    def noted(guard: dict[str, Any]) -> dict[str, Any]:
        if not guard.get("amount_field"):
            return guard
        unit = service_unit(str(guard.get("tool")), guard["amount_field"], tools, told, explicit=True)
        guard = guard | {"unit": list(unit) if unit else "unknown"}
        if ask := guard.get("approval_amount_field") and guard.get("approval_tool"):
            other = approval_unit(str(ask), guard["approval_amount_field"], unit, tools, told)
            guard |= {"approval_unit": list(other) if other else "unknown"}
        return guard
    return mold | {"guards": [noted(g) for g in mold["guards"]]}


# --- where and whom to ask ------------------------------------------------------------------------------------------------------
ROUTE = re.compile(r"^(?:approval_)?(?:channel|approver|recipient|to|assignee|queue|group|team|manager|room|destination)(?:_(?:id|name|email|key))?$")
_CHANNEL = (re.compile(r"#([\w-]*[a-z][\w-]*)", re.I), re.compile(r"\bchannel\s+(?:named\s+|called\s+|is\s+)?[\"'`*]*([a-z][\w-]*-[\w-]+)", re.I),
            re.compile(r"\b([a-z][\w-]*-[\w-]+)[\"'`*]*\s+channel\b", re.I), re.compile(r"\bchannel\s+(?:named\s+|called\s+)?[\"'`]([\w-]+)[\"'`]", re.I))


def snake(name: Any) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[-.\s]+", "_", str(name)).lower()


def same_place(one: Any, other: Any) -> bool:
    return str(one).strip().lstrip("#@").casefold() == str(other).strip().lstrip("#@").casefold()


def route_fields(tools: dict[str, Any], ask: Any) -> tuple[list[str], list[str]]:
    """The arguments with which an approval request says where it goes, and those of them that it needs."""
    fields, needed = _fields(tools, ask) or {}, ((tools.get(ask) or {}).get("input_schema") or {}).get("required") or [] if isinstance(ask, str) else []
    found = [f for f in fields if ROUTE.search(snake(f))]
    return found, [f for f in found if f in needed and len((fields[f] or {}).get("enum") or ()) != 1]


def _own_name(person: dict[str, Any]) -> str:
    """"Tomás · Office accounts" is called Tomás; what follows is a department."""
    return re.split(r"\s*[·|,(–—]\s*", str(person.get("display_name") or person.get("name") or ""))[0]


def settle_routes(mold: dict[str, Any], tools: dict[str, Any], team: list[dict[str, Any]] = (), texts: dict[str, str] | None = None,
                  asked: dict[str, str] | None = None, earlier: list[dict[str, Any]] = ()) -> dict[str, Any]:
    """Fills in what the client's own words already settle: the one channel that the rules about this approval name, and the people of the client whom
    they name as the ones who approve. `asked`: who gave each answer, because a person says "my yes". `earlier`: the guards before a change, which
    count where the change names nobody. The gateway enforces both."""
    rules = {str(r.get("id")): r for r in mold["rules"]}

    def settled(guard: dict[str, Any]) -> dict[str, Any]:
        if not guard.get("approval_tool"):
            return guard
        own = [r for i in guard.get("rules") or [] if (r := rules.get(str(i))) and r["source"].get("type") in CONFIRMED]
        words = [c for r in own for text in (str(r["text"]), *_sources(r, texts or {})) for c in _CLAUSE.split(text)]
        before = next((g for g in earlier if (g.get("tool"), g.get("approval_tool")) == (guard.get("tool"), guard["approval_tool"])), {})
        route = {k: v.strip().lstrip("#") if isinstance(v, str) else v for k, v in (guard.get("approval_route") or {}).items() if v not in (None, "")}
        for field in route_fields(tools, guard["approval_tool"])[0]:
            if field not in route and "channel" in snake(field):
                named = {m[1].casefold() for text in words for p in _CHANNEL for m in p.finditer(text)}
                route |= {field: next(iter(named))} if len(named) == 1 else {}
            if field not in route and (old := (before.get("approval_route") or {}).get(field)) is not None:
                route[field] = old
        people: dict[str, dict[str, Any]] = {}
        for person in team:
            role = str(person.get("role") or "").split()
            names = {str(person.get("id") or ""), *role[-1:], *re.findall(r"\w{3,}", _own_name(person)), str(person.get("role") or "")} - {""}
            for rule in own:
                # A channel such as #accounts names a place, not the people who work in accounts.
                clauses = [re.sub(r"#[\w-]+", " ", c) for c in _CLAUSE.split(str(rule["text"])) if speaks_of_approval(c) or _NEEDS.search(c)]
                mine = [c for name, text in (texts or {}).items() if re.search(rf"\b{re.escape(name)}\b", str(rule["source"].get("ref")))
                        and (asked or {}).get(name) == person.get("id") for c in _CLAUSE.split(text)
                        if re.search(r"\bmy (?:yes|ok|okay|approval|permission|sign-?off)\b|\bI (?:have to |must |need to |want to )?approve\b", c, re.I)]
                if mine or any(re.search(rf"\b{re.escape(n)}\b", c, re.I) for n in names for c in clauses):
                    people[str(person["id"])] = {"id": person["id"], "name": person.get("display_name") or person.get("name"), "role": person.get("role")}
        return guard | {"approval_route": route, "approvers": list(people.values()) or before.get("approvers")}
    return mold | {"guards": [settled(g) for g in mold["guards"]]}


def _without_limit_word(lead: str) -> str:
    """The words before a limit word: "no longer above " -> "no longer "."""
    for pattern in (_UP_TO, _ABOVE, _FROM, _BELOW):
        if found := pattern.search(lead):
            return lead[:found.start()]
    return lead


def _owner(clause: str, at: int, tool: str, others: list[str]) -> str | None:
    """Whose limit is this number? The payment that was named last before it, otherwise the first one after it."""
    named = [(place, t) for t in {*others, tool} for place in _spots(t, clause)]
    before = [p for p, _ in named if p < at]
    place = max(before) if before else min((p for p, _ in named), default=None)
    owners = sorted(t for p, t in named if p == place)
    return tool if tool in owners else owners[0] if owners else None


def _needs_without_amount(clause: str) -> bool:
    """"Every refund to a new card needs approval": no amount can stand for that, so a limit alone would let such a payment through."""
    for part in re.split(r"[,;]?\s+(?:and|but|also|plus)\s+", clause):
        if not re.search(r"\d", part) and not re.search(r"\b(?:above|over|beyond|more|higher|larger|limit)\b", part, re.I) and any(
                _NEEDS.search(p) and not _FREE.search(p) and not re.match(r"\s*(?:if|when\w*|while|once|until|after|before|as)\b", p, re.I) for p in part.split(",")):
            return True
    return False


def _conditional(text: str) -> bool:
    """Does an exemption in these words hang on anything but the amount? "Refunds up to $50 need no approval if the customer is verified"."""
    clauses = _CLAUSE.split(text)
    for place, clause in enumerate(clauses):
        if _FREE.search(clause) and not _DEMAND.search(clause):
            parts = [p for p in re.split(r",|\b(?:and|but|while)\b", clause) if _FREE.search(p) or not _YES.search(p)]
            follows = clauses[place + 1] if place + 1 < len(clauses) else ""
            if any(_IF.search(_IF_AMOUNT.sub(" ", p)) for p in parts) or re.match(
                    r"\s*(?:(?:but|and)\s+)?(?:only|except|unless|provided|if)\b|\s*(?:that|this|it|they)\b[^.;]*\b(?:only|appl\w+|if|when|for|unless)\b", follows, re.I):
                return True
    return False


def per_record(text: str, tool: str, tools: dict[str, Any], events: list[dict[str, Any]]) -> str | None:
    """The record whose payments this rule adds up: an argument of the payment, a field of an event, or "case". "?" if it cannot be recognised."""
    known = [*(_fields(tools, tool) or {}), *(f for e in events if isinstance(e.get("payload"), dict) for f in e["payload"])]
    adds = bool(_TOGETHER.search(text))
    for clause in (c for c in _CLAUSE.split(text) if _YES.search(c) or _TOGETHER.search(c)):
        for noun in (m[1] or m[2] for m in _EACH.finditer(clause)):
            noun = noun.lower()
            if noun in _action(tool) or noun in ("payment", "refund", "credit"):
                continue
            if found := next((f for f in known if re.fullmatch(rf"{re.escape(noun)}(?:_(?:id|no|number|ref|key))?", f, re.I)), None):
                return found
            if noun in _CASES:
                return "case" if noun in ("case", "request") else "?"
    return "?" if adds else None


def thresholds(text: str, tool: str, others: list[str], unit: Unit, any_currency: bool = False) -> set[tuple[Decimal, bool]] | None:
    """The amounts, in the service's unit, from which these words ask for an approval of this action, and whether the amount itself needs one.
    None if an amount has no unit, another currency, a form that cannot be read for certain, or if what stays below it is free only on a condition.
    `any_currency`: each payment names its own currency, so the gateway compares that with the currency of the limit."""
    found: set[tuple[Decimal, bool]] = set()
    if _conditional(text) and any(_SMALLER.search(c) for c in _CLAUSE.split(text) if _FREE.search(c) and concerns(tool, c, others)):
        return None
    for clause in (c for c in _CLAUSE.split(text) if _YES.search(c) and concerns(tool, c, others)):
        free = bool(_FREE.search(clause)) and not _DEMAND.search(clause)
        asks = speaks_of_approval(clause) or not _FREE.search(clause)
        if asks and _needs_without_amount(clause):
            return None
        for money in _MONEY.finditer(clause):
            lead, tail = clause[:money.start()], clause[money.end():]
            if not lead.endswith((" ", ">", "≥", "=")):
                lead += " "
            if _OLD.search(_without_limit_word(lead)):
                continue
            # Each form says who needs an approval. A form that does not fit the rest of the clause is unclear.
            if _UP_TO.search(lead):
                included = False if free or re.search(r"\bwithout\b", clause, re.I) else None
            elif _ABOVE.search(lead):
                included = False if asks else None
            elif _FROM.search(lead) or _OR_MORE.match(tail):
                included = True if asks else None
            elif _BELOW.search(lead):
                included = True if free else None
            else:
                continue  # not a limit
            bare = not (money["before"] or money["after"])
            if bare and _NOT_MONEY.match(tail) or _owner(clause, money.start(), tool, others) not in (None, tool):
                continue
            named = _one(_units(f"{money['before'] or ''} {money['after'] or ''}"))
            if included is None or named is None or _ADDED_UP.search(clause) or named[1] and not any_currency and named[1] != unit[1]:
                return None
            amount = Decimal(money["number"].replace(",", "")) * {"k": 1000, "m": 1_000_000}.get((money["times"] or "").lower(), 1)
            found.add((amount * (1 if named[0] else 100) / (1 if unit[0] else 100), included))
    return found


def _agrees(limit: float, amounts: set[tuple[Decimal, bool]] | None) -> bool:
    """The limit is the lowest amount that the words give. "250 or more" counts 250 itself, so the limit lies just below it."""
    if not amounts:
        return False
    lowest, included = min(amounts, key=lambda a: (a[0], not a[1]))
    return lowest - 1 <= Decimal(str(limit)) < lowest if included else Decimal(str(limit)) == lowest


def _limit_currency(text: str, unit: Unit) -> str | None:
    named = {c for _, c in _units(text) if c}
    return next(iter(named)) if len(named) == 1 else unit[1] if not named else None


# --- exemptions --------------------------------------------------------------------------------------------------------------------
def _left(text: str, tool: str, more: set[str] = frozenset()) -> set[str]:
    """The words that say more than "this payment needs no approval"."""
    known = _PLAIN | more | {w for w in tool.lower().split("_")}
    return {w for w in re.findall(r"[a-z]+|\d+", text.lower().replace("n't", " not")) if w not in known and w.rstrip("s") not in known and not _KINDS.match(w) and w != "s"}


def _frees(text: str, tool: str, money: list[str]) -> bool:
    return concerns(tool, text, money) and bool(_FREE.search(text)) and not speaks_of_approval(text) and not re.search(r"\d", text)


def _meaning(condition: dict[str, Any]) -> set[str]:
    words = [*re.findall(r"[a-z]+", condition["field"].lower()), *re.findall(r"[a-z]+", str(condition["is"]).lower())]
    return {w.rstrip("s") for w in words} | set(words)


def _fits(text: str, tool: str, conditions: list[dict[str, Any]]) -> bool:
    """Do these conditions say everything that this exemption hangs on, and nothing else?"""
    said = {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower())}
    for condition in conditions:
        value = condition["is"]
        key = {w.rstrip("s") for w in re.findall(r"[a-z]+", (condition["field"].rpartition(".")[2] if isinstance(value, bool) else str(value)).lower())} - {"is", "ha", "flag", "id"}
        if not key or not key <= said:
            return False
    tail = (_IF.search(text) or re.search("$", text)).start()
    rest = _FREE.sub(" ", text[tail:] if tail > (_FREE.search(text) or re.search("^", text)).start() else text)
    denies = bool(re.search(r"\b(?:not|no|never|unless|without|except)\b|n't", rest, re.I))
    return not _left(text, tool, _LINKS | {w for c in conditions for w in _meaning(c)}) and denies == any(c["is"] is False for c in conditions) and not re.search(
        r"\bor\b", text, re.I)


def _condition_problem(condition: Any, tool: str, tools: dict[str, Any]) -> str | None:
    if not isinstance(condition, dict) or not isinstance(condition.get("args"), dict) or not isinstance(condition.get("field"), str) or not condition["field"]:
        return 'each entry of unless needs "tool", "args", "field" and "is"'
    asked = tools.get(condition.get("tool")) or {}
    schema = asked.get("input_schema") or {}
    if not asked or "idempotency_key" in (schema.get("properties") or {}) or asked.get("read_only") is False:
        return f"unless: {condition.get('tool')!r} is not a service that only reads"
    if set(condition["args"]) - set(schema.get("properties") or {}) or set(schema.get("required") or []) - set(condition["args"]) or not condition["args"]:
        return f"unless: args must map the arguments {sorted(schema.get('required') or [])} of {condition['tool']} to arguments of {tool}"
    if set(map(str, condition["args"].values())) - set(_fields(tools, tool) or {}):
        return f"unless: {sorted(map(str, condition['args'].values()))} must be arguments of {tool}"
    return None if isinstance(condition.get("is"), (bool, str, int)) and condition["is"] != "" else "unless: is must be the exact value that frees the payment"


# --- the decision for each service ---------------------------------------------------------------------------------------------------
def _sources(rule: dict[str, Any], texts: dict[str, str]) -> list[str]:
    """The client's own words that a rule names: answers (Q4), documents, or the request."""
    source = rule["source"]
    names = {n for n in texts if n and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", str(source.get("ref")))}
    return [texts[n] for n in names | ({"request"} & texts.keys() if source.get("type") == "request" else set())]


def check_approvals(mold: dict[str, Any], tools: dict[str, dict[str, Any]], texts: dict[str, str] | None = None,
                    fresh: set[str] | None = None) -> list[str]:
    """Everything that leaves a payment without a settled decision. `texts`: the client's own words by name, which must prove a limit;
    `fresh`: only these rules were made from them."""
    return [text for _, text in _problems(mold, tools, texts, fresh)]


def _problems(mold, tools, texts, fresh) -> list[tuple[str | None, str]]:
    """Each problem with the service that it leaves open; None if that cannot be said."""
    rules, found, covered = {str(r.get("id")): r for r in mold["rules"]}, [], set()
    money = paying(tools, mold["guards"])
    words = {r: str(rule.get("text")) for r, rule in rules.items()}
    confirmed = {r for r, rule in rules.items() if rule["source"].get("type") in CONFIRMED}
    told = [words[r] for r in sorted(confirmed)] + list((texts or {}).values())

    def needs(tool: Any, ok: Any, text: str) -> bool:
        if not ok:
            found.append((tool if isinstance(tool, str) else None, text))
        return bool(ok)

    for guard in mold["guards"]:
        name, limit, ask = guard.get("tool"), guard.get("limit"), guard.get("approval_tool")
        own, asked = _fields(tools, name), _fields(tools, ask)
        if not needs(name, own is not None, f"guard: {name!r} is not a service that changes something"):
            covered |= {str(r) for r in guard.get("rules") or []}
            continue
        unit, others = service_unit(name, guard.get("amount_field"), tools, told), sorted({*money, name})
        # A mold from before this field: the guard belongs to the confirmed rules that give its limit.
        named = [str(r) for r in guard.get("rules") or []] if "rules" in guard else [
            r for r in sorted(confirmed) if type(limit) in (int, float) and math.isfinite(limit) and unit and speaks_of_approval(words[r])
            and _agrees(limit, thresholds(words[r], name, others, unit))]
        needs(name, ask is None or asked is not None and ask != name,
              f"guard of {name}: approval_tool {ask!r} must be another service that changes something, or null if there is none")
        for label, fields in (("amount_field", own), ("approval_amount_field", asked or {})):
            needs(name, guard.get(label) is None or guard[label] in fields and _numeric(fields[guard[label]]),
                  f"guard of {name}: {guard.get(label)!r} is not a numeric argument; the arguments are {sorted(fields)}")
        unknown = [r for r in named if r not in rules]
        held = bool(guard.get("held")) and limit is None and not named  # by the harness, because no rule says anything
        if not held and not needs(name, named and not unknown,
                                  f"guard of {name}: rules must name the rules about this approval" + (f"; there is no {unknown}" if named else "")):
            continue
        about = [r for r in named if concerns(name, words[r], others)]
        covered |= set(about if limit is not None else named)  # without a limit every use waits, whatever the rule means
        needs(name, about or limit is None, f"guard of {name}: the rules {named} speak of another payment, not of this one")
        needs(name, guard.get("amount_field") is not None or _amount_field(tools, name) is None, f"guard of {name}: name its amount argument in amount_field")
        if guard.get("amount_field") and _amount_field(tools, ask) and needs(
                name, guard.get("approval_amount_field") is not None, f"guard of {name}: name the amount argument of {ask} in approval_amount_field"):
            exact = service_unit(name, guard["amount_field"], tools, told, explicit=True)
            other = approval_unit(ask, guard["approval_amount_field"], exact, tools, told)
            needs(name, exact is None or other is not None and (other[1] or exact[1]) == (exact[1] or other[1]),
                  f"guard of {name}: {'nothing settles in which unit ' + ask + ' counts money' if other is None else ask + ' counts another currency'}, so its approval "
                  "proves nothing. Set approval_tool and approval_amount_field to null")
        where, needed = route_fields(tools, ask)
        route = guard.get("approval_route") if isinstance(guard.get("approval_route"), dict) else {}
        for field in where if ask and "held" not in guard else ():
            if (value := route.get(field)) is None:
                needs(name, field not in needed, f"guard of {name}: {ask} needs {field}. Put the value that the client wants into approval_route, and state it in the "
                                                 "confirmed rule about this approval. If nobody named one, set approval_tool and approval_amount_field to null")
            else:
                # Without the client's words, as at the gate, this was already proven when the mold was made.
                needs(name, texts is None or value in ((asked or {}).get(field) or {}).get("enum", ()) or any(re.search(rf"(?<![\w-]){re.escape(str(value).lstrip('#@'))}(?![\w-])", t, re.I)
                                                                                              for t in told),
                      f"guard of {name}: no confirmed rule and no answer names {value!r} as {field} of the approval. Use the one that the client named")
        conditions, multiple = guard.get("unless") or [], _currency_field(tools, name) is not None
        if conditions:
            wrong = next(filter(None, (_condition_problem(c, name, tools) for c in conditions)), None) if isinstance(conditions, list) else "unless must be a list"
            if wrong or limit is not None:
                needs(name, False, f"guard of {name}: {wrong or 'unless belongs to a guard with limit null; a limit and a condition together are not settled'}")
                continue
            freeing = [r for r in about if r in confirmed and _frees(words[r], name, others) and _fits(words[r], name, conditions)]
            if needs(name, freeing, f"guard of {name}: no confirmed rule of {named} says in one plain sentence that this payment needs no approval under exactly "
                     "the conditions in unless. Without such a rule leave unless out") and texts is not None and (judged := [r for r in freeing if fresh is None or r in fresh]):
                needs(name, any(_frees(c, name, others) and _fits(c, name, conditions) for r in judged for t in _sources(rules[r], texts) for c in _CLAUSE.split(t)),
                      f"guard of {name}: the source that {judged} name does not state this exemption with exactly these conditions. Leave unless out")
        if limit is None:
            continue
        if not needs(name, not isinstance(limit, bool) and isinstance(limit, (int, float)) and math.isfinite(limit) and limit >= 0,
                     f"guard of {name}: limit must be a number in the service's own unit, or null when the terms are not settled"):
            continue
        if not needs(name, None not in (guard.get("amount_field"), ask, guard.get("approval_amount_field")),
                     f"guard of {name}: a limit needs amount_field, approval_tool and approval_amount_field; otherwise set it to null"):
            continue
        if limit == 0:
            continue  # the strictest limit needs no proof
        if not needs(name, unit, f"guard of {name}: nothing settles in which unit this service counts money, so no limit is settled. Set limit to null, "
                                 "or add the confirmed rule that names the unit of all amounts"):
            continue
        given = {r: thresholds(words[r], name, others, unit, multiple) for r in about if r in confirmed}
        proven = [r for r, amounts in given.items() if _agrees(limit, amounts)]
        if not needs(name, proven, f"guard of {name}: no confirmed rule of {named} states the limit {limit} for this payment, with its unit and as the amount "
                                   "above which an approval is needed. If the client did not settle it, set limit to null: then every use waits for a "
                                   "person's approval"):
            continue
        stated = {_limit_currency(words[r], unit) for r in proven}
        currency = stated.pop() if len(stated) == 1 else None
        needs(name, not multiple or currency, f"guard of {name}: each payment names its own currency, but no rule says for which one the limit counts. Set limit to null")
        needs(name, guard.get("currency") == currency or guard.get("currency") is None and not multiple,
              f"guard of {name}: currency must be {currency!r}, the currency of the limit")
        adding = {record for r in words if r in about or r in confirmed and _TOGETHER.search(words[r]) and concerns(name, words[r], others)
                  if (record := per_record(words[r], name, tools, mold.get("events") or []))}
        if needs(name, "?" not in adding and len(adding) <= 1, f"guard of {name}: the rules add payments up, but not for one record that the payment or its event names. "
                                                               "Set limit to null"):
            needs(name, guard.get("per") == next(iter(adding), None), f"guard of {name}: per must be {next(iter(adding), None)!r}, because the rules "
                  + ("add up all payments of it" if adding else "do not add payments up"))
        needs(name, all(not amounts and amounts is not None or r in proven for r, amounts in given.items()),
              f"guard of {name}: the rules {sorted(given)} give different or unclear limits, so none is settled. Set limit to null")
        if texts is not None and (judged := [r for r in proven if fresh is None or r in fresh]):
            needs(name, any(_agrees(limit, thresholds(t, name, others, unit, multiple)) for r in judged for t in _sources(rules[r], texts)),
                  f"guard of {name}: the source that {judged} name does not state the limit {limit} for this payment. Name the answer or document "
                  "that does, or set limit to null")

    free = {str(e.get("tool")): e for e in mold.get("no_approval") or [] if isinstance(e, dict)}
    guarded = {g.get("tool") for g in mold["guards"]}
    for tool in money:
        if tool in guarded:
            needs(tool, tool not in free, f"{tool} has a guard and is also in no_approval; only one of the two can be right")
            continue
        freed = [r for r in map(str, (free.get(tool) or {}).get("rules") or []) if r in confirmed and _frees(words[r], tool, money)]
        if hanging := [r for r in freed if _conditional(words[r]) or _left(words[r], tool)]:
            needs(tool, False, f"{tool}: the rules {hanging} free this payment only under a condition ({', '.join(sorted(set().union(*(_left(words[r], tool) for r in hanging))))}"
                  "), or say more than one thing. Give it a guard with limit null, and the conditions in unless if a reading service shows them; or, if the client "
                  "named no condition, say in one plain rule that this payment needs no approval")
            continue
        if freed and texts is not None and (judged := [r for r in freed if fresh is None or r in fresh]):
            needs(tool, any(_frees(c, tool, money) and not _conditional(t) for r in judged for t in _sources(rules[r], texts) for c in _CLAUSE.split(t)),
                  f"{tool}: the source that {judged} name does not say without a condition that this payment needs no approval. Give it a guard with limit null")
        asking = [r for r in words if speaks_of_approval(words[r]) and concerns(tool, words[r], money)]
        needs(tool, freed and not asking, f"{tool} moves money, but nothing settles whether it needs an approval"
              + (f" (rules {asking} speak of one)" if asking else "") + ". Add a guard for it, with limit null if the terms are open; or name in "
              "no_approval the confirmed rule that says that none is needed")
    if open_rules := [r for r, text in words.items() if r not in covered and speaks_of_approval(text)]:
        found.append((None, f"rules {open_rules} speak of an approval, but no guard names them. Add a guard for each tool that they concern, with "
                            "limit null if the amount is not settled, and approval_tool null if no service can ask"))
    return found


def hold(mold: dict[str, Any], tools: dict[str, dict[str, Any]], texts: dict[str, str] | None = None,
         fresh: set[str] | None = None) -> dict[str, Any]:
    """The same mold, where every payment without a settled decision waits for a person at every use."""
    problems = _problems(mold, tools, texts, fresh)
    if not problems:
        return mold
    money = paying(tools, mold["guards"])
    words = {str(r.get("id")): str(r.get("text")) for r in mold["rules"]}
    asking = [r for r, text in words.items() if speaks_of_approval(text)]
    held = {t for t, _ in problems if t in money}
    if any(tool is None for tool, _ in problems):  # a rule that no guard names: hold every payment that it can mean
        held |= {t for t in money if any(concerns(t, words[r], money) for r in asking)} or set(money)
    kept = [g for g in mold["guards"] if g.get("tool") not in held and (g.get("tool") in money or g.get("tool") not in {t for t, _ in problems})]
    ask = next((a for a in [*(g.get("approval_tool") for g in mold["guards"]), *(n for n in tools if "approv" in n.lower())]
                if _fields(tools, a) is not None and a not in money and "approv" in a.lower()), None)
    for tool in sorted(held):
        guard = {"tool": tool, "amount_field": _amount_field(tools, tool), "limit": None, "approval_tool": ask,
                 "approval_amount_field": _amount_field(tools, ask), "rules": [r for r in asking if concerns(tool, words[r], money)] or asking,
                 "held": "; ".join(p for t, p in problems if t in (tool, None))[:400]}
        if any(t == tool for t, _ in _problems(mold | {"guards": [guard], "no_approval": []}, tools, None, None)):  # such as another unit
            guard |= {"approval_tool": None, "approval_amount_field": None}
        kept.append(guard)
    return mold | {"guards": kept, "no_approval": [e for e in mold.get("no_approval") or [] if isinstance(e, dict) and e.get("tool") not in held],
                   "open_points": [*(mold.get("open_points") or []), *(f"When does {t} need an approval? Until this is settled, every use waits for one."
                                                                       for t in sorted(held))]}


def settle_limits(mold: dict[str, Any], tools: dict[str, dict[str, Any]], texts: dict[str, str], asked: dict[str, str] | None = None,
                  team: list[dict[str, Any]] = ()) -> dict[str, Any]:
    """Where a guard fails its proof although the client's own words state exactly one limit for this payment, the guard and its rule take those
    words. "Above 300" for a client who said "300 or more" is such a slip. The result must pass every proof; otherwise nothing changes."""
    names = {str(p.get("id")): _own_name(p) or str(p.get("id")) for p in team}
    for place, guard in enumerate(mold["guards"]):
        tool = guard.get("tool")
        money, told = paying(tools, mold["guards"]), [str(r.get("text")) for r in mold["rules"] if r["source"].get("type") in CONFIRMED] + list(texts.values())
        if tool not in money or guard.get("unless") or guard.get("approval_tool") is None and not guard.get("held") or guard.get("limit") is not None and not any(
                t == tool for t, _ in _problems(mold, tools, texts, None)):
            continue
        unit, multiple = service_unit(tool, guard.get("amount_field"), tools, told), _currency_field(tools, tool) is not None
        if not unit:
            continue
        stated: dict[str, tuple[Decimal, bool]] = {}
        unclear = False
        for name, text in texts.items():
            for clause in _CLAUSE.split(text):
                if not speaks_of_approval(clause) or not _spots(tool, clause):
                    continue
                found = thresholds(clause, tool, money, unit, multiple)
                unclear |= not found  # another term for the same payment: nothing is settled
                if found:
                    stated.setdefault(name, min(found, key=lambda a: (a[0], not a[1])))
        mine = [i for i, r in enumerate(mold["rules"]) if str(r.get("id")) in map(str, guard.get("rules") or []) and r["source"].get("type") in CONFIRMED
                and speaks_of_approval(str(r.get("text"))) and len([c for c in _CLAUSE.split(str(r["text"])) if c.strip()]) == 1]
        if unclear or len(set(stated.values())) != 1 or len(mine) != 1:
            continue
        source = min(stated, key=lambda n: (n == "request", not re.fullmatch(r"Q\d+", n), int(n[1:]) if re.fullmatch(r"Q\d+", n) else 0, n))
        words = next(c.strip() for c in _CLAUSE.split(texts[source]) if speaks_of_approval(c) and _spots(tool, c) and thresholds(c, tool, money, unit, multiple))
        if who := names.get(str((asked or {}).get(source))):
            words = re.sub(r"\bmy (?=yes|ok|okay|approval|permission|sign-?off)", f"{who}'s ", words, flags=re.I)
        lowest, included = stated[source]
        limit = lowest - 1 if included else lowest
        if limit != limit.to_integral_value():
            continue
        rule = mold["rules"][mine[0]]
        kind = "request" if source == "request" else "person" if re.fullmatch(r"Q\d+", source) else "document"
        rules = [*mold["rules"]]
        rules[mine[0]] = rule | {"text": words.rstrip(".") + ".", "source": rule["source"] | {"type": kind, "ref": source}}
        ask = guard.get("approval_tool")
        new = {k: v for k, v in guard.items() if k != "held"} | {"limit": int(limit), "currency": _limit_currency(words, unit), "per": per_record(
            words, tool, tools, mold.get("events") or []), "amount_field": guard.get("amount_field") or _amount_field(tools, tool),
            "approval_amount_field": guard.get("approval_amount_field") or _amount_field(tools, ask), "rules": [str(rule["id"])]}
        uses = [s | {"use": f"Ask for the approval that rule {rule['id']} demands."} if isinstance(s, dict) and s.get("tool") == ask and re.search(
            r"\d", str(s.get("use"))) else s for s in mold.get("services") or []]  # it may still name the limit that was wrong
        tried = mold | ({"services": uses} if uses else {}) | {"rules": rules, "guards": [*mold["guards"][:place], new, *mold["guards"][place + 1:]], "open_points": [
            p for p in mold.get("open_points") or [] if not str(p).startswith(f"When does {tool} need an approval?")]}
        tried = settle_routes(tried, tools, team, texts, asked)
        if not any(t == tool for t, _ in _problems(tried, tools, texts, None)):
            mold = tried
    return mold


def drop_unfounded(mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A guard on a service that moves no money, although none of its rules speaks of an approval, is the model's own idea. It would forbid that
    service for good. It becomes an open point. A guard on a payment always stays."""
    money, rules = set(paying(tools, mold["guards"])), {str(r.get("id")): str(r.get("text")) for r in mold["rules"]}
    loose = [g for g in mold["guards"] if _fields(tools, g.get("tool")) is not None and g["tool"] not in money and g.get("approval_tool") is None
             and g.get("rules") and not any(speaks_of_approval(rules.get(str(r), "approval")) for r in g["rules"])]
    if not loose:
        return mold
    return mold | {"guards": [g for g in mold["guards"] if g not in loose], "open_points": [*(mold.get("open_points") or []), *(
        f"Does {g['tool']} need an approval? No rule of the client asks for one." for g in loose)]}


def name_proof(mold: dict[str, Any], tools: dict[str, dict[str, Any]], texts: dict[str, str], fresh: set[str] | None = None) -> dict[str, Any]:
    """Models often name the wrong answer as the source of a limit. If another of the client's texts states exactly this limit, and none states a
    different one, the rule gets that source. Nothing else about the rule changes, and a limit that no text states stays unproven."""
    rules, money = {str(r.get("id")): r for r in mold["rules"]}, paying(tools, mold["guards"])
    mold = mold | {"guards": [dict(g) for g in mold["guards"]]}
    told = [str(r.get("text")) for r in mold["rules"] if r["source"].get("type") in CONFIRMED] + list(texts.values())
    for guard in mold["guards"]:
        tool, limit = guard.get("tool"), guard.get("limit")
        if _fields(tools, tool) is None or type(limit) not in (int, float) or not math.isfinite(limit) or not (
                unit := service_unit(tool, guard.get("amount_field"), tools, told)):
            continue
        multiple = _currency_field(tools, tool) is not None
        about = [str(rules[r].get("text")) for r in map(str, guard.get("rules") or []) if r in rules]
        if guard.get("currency") is None and len(named := {_limit_currency(t, unit) for t in about if _agrees(limit, thresholds(t, tool, money, unit, multiple))}) == 1:
            guard["currency"] = named.pop()
        if guard.get("per") is None and len(adds := {per_record(t, tool, tools, mold.get("events") or []) for t in about} - {None}) == 1 and "?" not in adds:
            guard["per"] = adds.pop()
        said = {n: found for n, t in texts.items() if (found := thresholds(t, tool, money, unit, multiple))}
        right = sorted((n for n in said if _agrees(limit, said[n])), key=lambda n: (n == "request", not re.fullmatch(r"Q\d+", n), n))
        for r in guard.get("rules") or list(rules):
            rule = rules.get(str(r)) or {}
            if rule and rule["source"].get("type") in CONFIRMED and (fresh is None or str(r) in fresh) and len(right) == len(said) > 0 and _agrees(
                    limit, thresholds(str(rule.get("text")), tool, money, unit, multiple)) and not any(t in _sources(rule, texts) for t in map(texts.get, right)):
                kind = "request" if right[0] == "request" else "person" if re.fullmatch(r"Q\d+", right[0]) else "document"
                rules[str(r)] = rule | {"source": rule["source"] | {"type": kind, "ref": right[0]}}
    return mold | {"rules": [rules[str(r.get("id"))] for r in mold["rules"]]}
