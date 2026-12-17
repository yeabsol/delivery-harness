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
                       r"\b(?:cumulative\w*|combined|altogether|in total|added up|daily|weekly|monthly|yearly)\b", re.I)
_NEEDS = re.compile(rf"\b(?:needs?|requires?|must (?:have|get)|always)\b[^,]*(?:{_APPROVAL})", re.I)
_COMMON = frozenset("get set create issue make post send request add new payment payments pay order orders line item tool service".split())
_KINDS = re.compile(r"\b(?:refund|credit|charge|payout|reimburse|transfer|discount|exchange|replacement|purchase|invoice|voucher)", re.I)
CONFIRMED = ("person", "document", "request")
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
def _units(text: str) -> set[Unit]:
    return {(bool(re.search(r"cent|pence|minor", m[0], re.I)),
             next((_CODES[w] for w in re.findall(r"us\$|[$€£]|\w+", m[0].lower()) if w in _CODES), None)) for m in _UNITS.finditer(text)}


def _one(found: set[Unit]) -> Unit | None:
    """None if no unit is named, or two that contradict each other."""
    sizes, currencies = {small for small, _ in found}, {c for _, c in found if c}
    return (sizes.pop(), next(iter(currencies), None)) if len(sizes) == 1 and len(currencies) <= 1 else None


def service_unit(tool: str, field: str | None, tools: dict[str, Any], told: list[str]) -> Unit | None:
    """The unit in which this service counts money: what its own argument says, then its description, then its neighbours, then the client.
    The closest source that says anything decides. If it contradicts itself, nothing is settled."""
    schema = (_fields(tools, tool) or {}).get(field or "")
    argument = f"{(field or '').replace('_', ' ')} {(schema.get('description') or '') if isinstance(schema, dict) else ''}"
    neighbours = [str(t.get("description") or "") for n, t in tools.items() if n.split("_")[0] == tool.split("_")[0]]
    general = [c for text in told for c in _CLAUSE.split(text) if not re.search(r"\d", c)
               and re.search(r"\b(?:amounts?|everything|all|prices?|sums?|units?|values?|money)\b", c, re.I)]
    for texts in ([argument], [str((tools.get(tool) or {}).get("description") or "")], neighbours, general):
        if found := {u for t in texts for u in _units(t)}:
            return _one(found)
    return None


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


def thresholds(text: str, tool: str, others: list[str], unit: Unit) -> set[tuple[Decimal, bool]] | None:
    """The amounts, in the service's unit, from which these words ask for an approval of this action, and whether the amount itself needs one.
    None if an amount has no unit, another currency, or a form that cannot be read for certain."""
    found: set[tuple[Decimal, bool]] = set()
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
            if included is None or named is None or _ADDED_UP.search(clause) or named[1] and unit[1] and named[1] != unit[1]:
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
            other = service_unit(ask, guard["approval_amount_field"], tools, told)
            needs(name, not (unit and other) or _one({unit, other}), f"guard of {name}: {ask} counts money in another unit, so its approval proves "
                                                                     "nothing. Set approval_tool and approval_amount_field to null")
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
        given = {r: thresholds(words[r], name, others, unit) for r in about if r in confirmed}
        proven = [r for r, amounts in given.items() if _agrees(limit, amounts)]
        if not needs(name, proven, f"guard of {name}: no confirmed rule of {named} states the limit {limit} for this payment, with its unit and as the amount "
                                   "above which an approval is needed. If the client did not settle it, set limit to null: then every use waits for a "
                                   "person's approval"):
            continue
        needs(name, all(not amounts and amounts is not None or r in proven for r, amounts in given.items()),
              f"guard of {name}: the rules {sorted(given)} give different or unclear limits, so none is settled. Set limit to null")
        if texts is not None and (judged := [r for r in proven if fresh is None or r in fresh]):
            needs(name, any(_agrees(limit, thresholds(t, name, others, unit)) for r in judged for t in _sources(rules[r], texts)),
                  f"guard of {name}: the source that {judged} name does not state the limit {limit} for this payment. Name the answer or document "
                  "that does, or set limit to null")

    free = {str(e.get("tool")): e for e in mold.get("no_approval") or [] if isinstance(e, dict)}
    guarded = {g.get("tool") for g in mold["guards"]}
    for tool in money:
        if tool in guarded:
            needs(tool, tool not in free, f"{tool} has a guard and is also in no_approval; only one of the two can be right")
            continue
        freed = [r for r in map(str, (free.get(tool) or {}).get("rules") or []) if r in confirmed and concerns(tool, words[r], money)
                 and _FREE.search(words[r]) and not speaks_of_approval(words[r]) and not re.search(r"\d", words[r])]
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


def name_proof(mold: dict[str, Any], tools: dict[str, dict[str, Any]], texts: dict[str, str], fresh: set[str] | None = None) -> dict[str, Any]:
    """Models often name the wrong answer as the source of a limit. If another of the client's texts states exactly this limit, and none states a
    different one, the rule gets that source. Nothing else about the rule changes, and a limit that no text states stays unproven."""
    rules, money = {str(r.get("id")): r for r in mold["rules"]}, paying(tools, mold["guards"])
    told = [str(r.get("text")) for r in mold["rules"] if r["source"].get("type") in CONFIRMED] + list(texts.values())
    for guard in mold["guards"]:
        tool, limit = guard.get("tool"), guard.get("limit")
        if _fields(tools, tool) is None or type(limit) not in (int, float) or not math.isfinite(limit) or not (
                unit := service_unit(tool, guard.get("amount_field"), tools, told)):
            continue
        said = {n: found for n, t in texts.items() if (found := thresholds(t, tool, money, unit))}
        right = sorted((n for n in said if _agrees(limit, said[n])), key=lambda n: (n == "request", not re.fullmatch(r"Q\d+", n), n))
        for r in guard.get("rules") or list(rules):
            rule = rules.get(str(r)) or {}
            if rule and rule["source"].get("type") in CONFIRMED and (fresh is None or str(r) in fresh) and len(right) == len(said) > 0 and _agrees(
                    limit, thresholds(str(rule.get("text")), tool, money, unit)) and not any(t in _sources(rule, texts) for t in map(texts.get, right)):
                kind = "request" if right[0] == "request" else "person" if re.fullmatch(r"Q\d+", right[0]) else "document"
                rules[str(r)] = rule | {"source": rule["source"] | {"type": kind, "ref": right[0]}}
    return mold | {"rules": [rules[str(r.get("id"))] for r in mold["rules"]]}
