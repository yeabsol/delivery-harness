"""Real records: how discovery gets to see them, where their amounts stand, and which facts of an action only a person's text can give."""

from __future__ import annotations

import re
from typing import Any

from .gateway import takes_key
from .identity import FREE_TEXT

# Words that make a price one of something else than an item: of a whole sale, of a service around it, or what the shop itself paid.
_NOT_ONE_ITEM = frozenset("total subtotal sum order orders subscription subscriptions plan membership delivery deliveries shipping shipment postage service box boxes basket cart "
                          "bundle package parcel invoice invoices payment payments booking bookings fee fees cost costs rate tax vat deposit discount tip".split())
MONEY = re.compile(r"amount|cents|price|total|credit|paid|refunded|remaining|deposit|cost|fee|balance", re.I)
_SAME_FACT = {"new", "requested", "wanted", "desired", "target", "delivery", "customer", "next", "chosen", "replacement", "preferred"}
WHY_RECORDS = "RECORDS: a real example to open on the practice copy"
WHY_PRICE = "PRICE: where the price of one item stands"
_ID_FIELD = re.compile(r"(?:^|_)(?:id|key|ref|number|no|uuid)$", re.I)
# An id has a digit and a letter, joined or not: T-101, ord_2001, LP1042. Times, dates, amounts and weeks are none.
_TOKEN = re.compile(r"(?<![\w€$£.@/-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[A-Za-z0-9][\w-]{2,60}(?![\w@/]|\.\d)")
_NO_ID = re.compile(r"\d{4}-\d\d(?:-\d\d.*)?|\d{4}-?w\d+|\d+(?:st|nd|rd|th|h|am|pm|min|hours?|days?|eur|usd|gbp|kg|g|ms|s)|https?.*|utf-?\d+", re.I)


def ids_in(value: Any) -> list[str]:
    """What looks like the id of a record in these words or answers, in the order of appearance."""
    if isinstance(value, dict):
        return list(dict.fromkeys(i for v in value.values() for i in ids_in(v)))
    if isinstance(value, list):
        return list(dict.fromkeys(i for v in value for i in ids_in(v)))
    return list(dict.fromkeys(t for t in _TOKEN.findall(value) if not _NO_ID.fullmatch(t))) if isinstance(value, str) else []


def one_key_readers(tools: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Reading services that open something by one text argument: {tool: argument}."""
    found = {}
    for name, tool in tools.items():
        needed = tool["input_schema"].get("required") or []
        if len(needed) == 1 and not takes_key(tool) and tool.get("read_only") is not False and (
                (tool["input_schema"].get("properties") or {}).get(needed[0]) or {}).get("type") == "string":
            found[name] = needed[0]
    return found


def record_question(arguments: list[str]) -> str:
    names = ", ".join(dict.fromkeys(a.replace("_", " ") for a in arguments if a != "query"))
    return (f"Which existing records can we open in the practice systems as real examples? Please give one real value for each of these that you know: {names}.")[:490]


PRICE_QUESTION = ("When one item of an order has to be refunded or credited, where do you look up the exact price of that one item: "
                  "in which system, record and field, or in which list?")


def amount_fields(samples: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Where numbers of money stand in the real answers of each service: {tool: ["items[].price", "total"]}."""
    found: dict[str, list[str]] = {}

    def walk(tool: str, value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                if isinstance(inner, (dict, list)):
                    walk(tool, inner, f"{path}{key}" + ("[]." if isinstance(inner, list) else "."))
                elif isinstance(inner, (int, float)) and not isinstance(inner, bool) and MONEY.search(str(key)):
                    if f"{path}{key}" not in found.setdefault(tool, []):
                        found[tool].append(f"{path}{key}")
        elif isinstance(value, list):
            for inner in value:
                walk(tool, inner, path)

    for sample in samples:
        if "result" in sample:
            walk(sample["tool"], sample["result"], "")
    return {tool: paths for tool, paths in found.items() if paths}


def is_item_price(path: str) -> bool:
    """Does this field clearly hold the price of one item? A fee, a cost or the price of a whole order is none, and a bare "price" counts only
    inside a list of things that are not whole sales. When in doubt, no: then the people are asked, and the case goes to a person."""
    *lists, key = path.split(".")
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).lower().split("_")
    if words == ["unit", "amount"]:
        return True
    if not {"price", "prices"} & set(words) or _NOT_ONE_ITEM & set(words):
        return False
    if len(words) > 1 and set(words) - {"price", "prices", "amount", "cents", "minor", "eur", "usd", "gbp"}:
        return True
    around = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", lists[-1]).lower() if lists else ""
    return around.endswith("[]") and not _NOT_ONE_ITEM & set(around.removesuffix("[]").split("_"))


def amounts_text(samples: list[dict[str, Any]], tools: dict[str, dict[str, Any]]) -> str:
    """For the specification, the builder and the examiner alike: where amounts stand, and whether the price of one item was ever seen."""
    reads = [s for s in samples if s["tool"] in tools and not takes_key(tools[s["tool"]])]
    found = amount_fields(reads)
    lines = [f"- {tool}: {', '.join(paths)}" for tool, paths in found.items()]
    if not any(is_item_price(path) for paths in found.values() for path in paths):
        lines.append("- HARNESS NOTE, not a rule of the client: THE PRICE OF ONE ITEM WAS NOT SEEN in any real record. The total of an order is not the price of one "
                     "of its items. Where one item has to be refunded or credited, read its price only from a field that clearly holds it; if there is none, move no "
                     "money for that item and pass the case to a person. This does not touch a refund of a whole order: its amount is the order's own total or "
                     "what remains of it, under the client's approval rules.")
    return "\n".join(lines)


_HARNESS_WORDS = re.compile(r"where amounts stand|harness note|\bnot (?:been )?(?:seen|shown|found) in any\b|\bin any real record", re.I)


def drop_harness_notes(mold: dict[str, Any], texts: dict[str, str]) -> dict[str, Any]:
    """What the harness tells the model about its own findings is no word of the client. A rule made of it goes; a client's rule that only repeats it
    in passing loses those sentences. What stays of such a rule must be supported by the answer or document that it cites."""
    if not isinstance(mold, dict) or not isinstance(mold.get("rules"), list) or not all(isinstance(r, dict) for r in mold["rules"]):
        return mold
    rules, gone = [], set()
    for rule in mold["rules"]:
        source = rule.get("source") if isinstance(rule.get("source"), dict) else {}
        text = str(rule.get("text"))
        if not _HARNESS_WORDS.search(f"{text} {source.get('reason')} {source.get('ref')}"):
            rules.append(rule)
            continue
        rest = " ".join(s for s in re.split(r"(?<=[.!?])\s+", text) if not _HARNESS_WORDS.search(s))
        cited = " ".join(t for name, t in texts.items() if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", str(source.get("ref"))))
        words = [set(re.findall(r"[a-z]{4,}|\d+", t.lower())) for t in (rest, cited)]
        if source.get("type") != "default" and len(words[0] & words[1]) >= 2:
            rules.append(rule | {"text": rest})
        else:
            gone.add(str(rule.get("id")))
    if not gone and rules == mold["rules"]:
        return mold

    def left(group: Any) -> Any:
        return [g | {"rules": [r for r in g["rules"] if str(r) not in gone]} if isinstance(g, dict) and isinstance(g.get("rules"), list) else g
                for g in group] if isinstance(group, list) else group
    named = re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, gone))})(?![\w-])") if gone else None
    result = mold | {"rules": rules, "guards": left(mold.get("guards")), "no_approval": left(mold.get("no_approval"))}
    if isinstance(mold.get("order"), list):
        result["order"] = [r for r in mold["order"] if str(r) not in gone]
    for key in ("precedence", "order_defaults"):
        if named and isinstance(mold.get(key), list):
            result[key] = [p for p in mold[key] if not named.search(str(p))]
    return result


def action_facts(tools: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    """{tool: {argument: argument}} for actions on a named record that need a fact which only the person can give, such as a new address."""
    found: dict[str, dict[str, str]] = {}
    for name, tool in tools.items():
        fields, needed = tool["input_schema"].get("properties") or {}, tool["input_schema"].get("required") or []
        if not takes_key(tool) or not any(_ID_FIELD.search(n) and n != "idempotency_key" for n in needed):
            continue
        for n in needed:
            schema = fields.get(n) or {}
            if schema.get("type") == "string" and "enum" not in schema and not _ID_FIELD.search(n) and not FREE_TEXT.search(n):
                found.setdefault(name, {})[n] = n
    return found


def reading_for(argument: str, readings: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The reading that gives this argument: the same name, or that name with a word such as "new". "until_week" is another fact than "week"."""
    words = set(argument.lower().split("_"))
    fits = [r for r in readings if r.get("type") in ("text", "choice", "number") and words <= (name := set(str(r.get("name")).lower().split("_"))) and name - words <= _SAME_FACT]
    return next((r for r in fits if r["name"] == argument), fits[0] if len(fits) == 1 else None)


def add_readings(mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """An app that changes an address has to learn the address. Where the mold forgot to ask the text for it, the harness adds the question."""
    if not isinstance(mold, dict) or not isinstance(mold.get("readings"), list) or not all(isinstance(r, dict) for r in mold["readings"]):
        return mold
    readings = list(mold["readings"])
    for tool, facts in action_facts(tools).items():
        for argument in facts:
            if reading_for(argument, readings) or any(r.get("name") == argument for r in readings):
                continue
            readings.append({"name": argument, "type": "text", "verbatim": True, "question": (
                f"Which {argument.replace('_', ' ')} does the person ask for, for the action \"{tool.replace('_', ' ')}\"? Copy it exactly as it is "
                "written in the message. Null if the message does not state it.")})
    return mold | {"readings": readings}
