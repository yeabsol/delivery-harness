"""Bundles: test data that cannot contradict itself.

The harness, not the examiner, supplies every record of a test. During discovery the client's practice services answered
with real records. This module groups them into bundles by the identifiers that records share (one customer, and only their
own orders, subscriptions, payments or tickets), derives a situation that no sample shows by changing one field of a bundle
consistently, and turns the examiner's template (placeholders and an expected outcome, no record values) into a test whose
every id, owner and amount comes from one bundle.

Nothing here knows a client. A record is joined to another by a value that both hold: an e-mail address, an id that a read
service takes as an argument, or an id that a message mentions. The names of the fields come from the tool schemas and the
events of the mold. A join that cannot be settled is refused, never guessed.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .approvals import snake
from .discovery import real_answers
from .gateway import takes_key

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ].*)?$")
TIME = re.compile(r"^\d{1,2}:\d{2}")
SHAPE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9][A-Za-z0-9_.:/#-]{1,60}$")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][\w~.\-]*)\}")
# Words for what a person paid or was charged, used only to find the ceiling of a refund. They name no client.
MONEY = re.compile(r"amount|cents|price|total|credit|deposit|paid|charge|fee|balance|payment|cost|sum", re.I)
OPERATIONS = ("shift_days", "set_flag", "clear", "shift_amount", "set_seen")
MAX_VARIANTS = 4
SHIFT_LIMIT = 400


class BundleError(ValueError):
    """The reason, as exact as possible, why a template cannot be turned into a test."""


@dataclass
class Unit:
    """One answer of a practice service, with the lookup that produced it."""

    n: int
    tool: str
    args: dict[str, Any]
    result: Any
    strong: dict[str, set[str]] = field(default_factory=dict)  # token -> names of the fields that hold it
    weak: set[str] = field(default_factory=set)  # tokens that its text only mentions
    role: str = "owned"  # anchor, owned or shared
    slot: str = ""

    @property
    def tokens(self) -> set[str]:
        return set(self.strong) | self.weak


@dataclass
class Bundle:
    id: str
    units: list[Unit]
    kinds: list[str]  # events that the anchor's lookup can belong to
    payload: dict[str, Any]  # event payload fields that the anchor's lookup arguments give
    party: list[str]  # what the records share: the anchor's e-mail-shaped and id-shaped values

    def unit(self, slot: str) -> Unit | None:
        return next((u for u in self.units if u.slot == slot), None)

    @property
    def anchor(self) -> Unit:
        return next(u for u in self.units if u.role == "anchor")

    @property
    def mine(self) -> list[Unit]:
        return [u for u in self.units if u.role != "shared"]

    def copy(self) -> Bundle:
        return Bundle(self.id, [Unit(u.n, u.tool, copy.deepcopy(u.args), copy.deepcopy(u.result), u.strong, u.weak, u.role, u.slot)
                                for u in self.units], self.kinds, self.payload, self.party)

    def show(self, limit: int = 1800) -> dict[str, Any]:
        """What the examiner sees: its records, with the names that its placeholders use."""
        return {"bundle": self.id, "event_kinds": self.kinds, "event_payload": self.payload, "records": [
            {"record": u.slot, "service": u.tool, "arguments": u.args, "role": u.role,
             "answer": u.result if u.role != "shared" else _short(u.result, limit)} for u in self.units]}


@dataclass
class BundleSet:
    bundles: list[Bundle] = field(default_factory=list)
    refused: list[dict[str, Any]] = field(default_factory=list)  # joins that were ambiguous, with the reason
    reconciled: list[str] = field(default_factory=list)  # copies of one record that disagreed, made to agree with the lookup by its own id

    def get(self, name: Any) -> Bundle | None:
        return next((b for b in self.bundles if b.id == name), None)


def projected_lookups(bundle: Bundle, tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill a sampled owner-list lookup from independently read records of this bundle."""
    if len(bundle.party) != 1:
        return []
    email, = bundle.party
    shapes: dict[str, set[tuple[str, str | None, str, frozenset[str]] | None]] = {}
    for sample in real_answers(samples):
        name, args, result = sample["tool"], sample["arguments"], sample["result"]
        schema = tools.get(name)
        if not schema or takes_key(schema) or len(args) != 1:
            continue
        key, value = next(iter(args.items()))
        if schema["input_schema"].get("required") != [key] or not isinstance(value, str) or not EMAIL.fullmatch(value):
            continue
        examples = shapes.setdefault(name, set())
        wrapper = next(iter(result)) if isinstance(result, dict) and len(result) == 1 else None
        rows = result[wrapper] if wrapper else result
        if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) and row.keys() == rows[0].keys() for row in rows):
            examples.add(None)
            continue
        owners = [column for column in rows[0] if "email" in snake(column).split("_")
                  and all(isinstance(row[column], str) and row[column].casefold() == value.casefold() for row in rows)]
        examples.add((key, wrapper, owners[0], frozenset(rows[0])) if len(owners) == 1 else None)

    projected = []
    for name, examples in shapes.items():
        if len(examples) != 1 or None in examples:
            continue
        key, wrapper, owner, columns = next(iter(examples))
        if any(u.tool == name and str(u.args.get(key, "")).casefold() == email for u in bundle.units):
            continue
        records = [u.result for u in bundle.mine if u.role == "owned" and u.tool != name and u.args
                   and isinstance(u.result, dict) and u.result.keys() == columns
                   and isinstance(u.result[owner], str) and u.result[owner].casefold() == email
                   and all(u.result.get(k) == v for k, v in u.args.items())]
        if records:
            records = list({json.dumps(row, sort_keys=True): row for row in records}.values())
            projected.append({"tool": name, "args": {key: records[0][owner]},
                              "result": copy.deepcopy({wrapper: records} if wrapper else records)})
    return projected


def _short(value: Any, limit: int) -> Any:
    text = json.dumps(value, ensure_ascii=False)
    return value if len(text) <= limit else text[:limit] + "..."


def scalars(value: Any, path: tuple[str, ...] = ()):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from scalars(item, (*path, str(key)))
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from scalars(item, (*path, str(number)))
    else:
        yield path, value


def nodes(value: Any, path: tuple[str, ...] = ()):
    """Every object in an answer with the path to it."""
    if isinstance(value, dict):
        yield path, value
        for key, item in value.items():
            yield from nodes(item, (*path, str(key)))
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from nodes(item, (*path, str(number)))


def _name(path: tuple[str, ...]) -> str:
    return next((p for p in reversed(path) if not p.isdigit()), "")


def id_names(tools: dict[str, dict[str, Any]], mold: dict[str, Any]) -> set[str]:
    """The names that this client's schemas give to identifiers: what a read service takes, and what an event carries."""
    names = {"id"}
    for tool in tools.values():
        if not takes_key(tool):
            names.update(snake(n) for n in tool["input_schema"].get("required") or [])
    for event in mold.get("events") or []:
        if event.get("kind") != "approval.decided" and isinstance(event.get("payload"), dict):
            names.update(snake(k) for k in event["payload"])
    return names


def _is_id(name: str, names: set[str]) -> bool:
    plain = snake(name)
    return plain.endswith("_id") or any(plain == n or plain.endswith(f"_{n}") for n in names)


def token(name: str, value: Any, names: set[str]) -> str | None:
    """A value that can name a record. Dates, times, amounts and plain words never can."""
    if value is None or isinstance(value, (bool, float)):
        return None
    if isinstance(value, int):
        return str(value) if _is_id(name, names) and value > 0 else None
    text = str(value).strip()
    if not text or DATE.match(text) or TIME.match(text):
        return None
    if EMAIL.match(text) or SHAPE.match(text) or _is_id(name, names) and " " not in text and len(text) <= 60:
        return text.casefold()
    return None


def _mentions(text: str, value: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text.casefold()) is not None


def _units(tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]], names: set[str]) -> list[Unit]:
    seen: dict[str, Unit] = {}
    for sample in real_answers(samples):
        tool = tools.get(sample["tool"])
        if tool is None or takes_key(tool):
            continue
        key = json.dumps([sample["tool"], sample.get("arguments")], sort_keys=True)
        old = seen.get(key)
        if old is None or len(json.dumps(sample["result"])) > len(json.dumps(old.result)):
            seen[key] = Unit(0, sample["tool"], copy.deepcopy(sample.get("arguments") or {}), copy.deepcopy(sample["result"]))
    units = list(seen.values())
    for number, unit in enumerate(units):
        unit.n = number
        for path, value in [*scalars(unit.result), *(((k,), v) for k, v in unit.args.items())]:
            if (tok := token(_name(path), value, names)) is not None:
                unit.strong.setdefault(tok, set()).add(snake(_name(path)))
    vocabulary = {t for u in units for t in u.strong if EMAIL.match(t) or re.search(r"\d", t)}
    for unit in units:
        texts = [v for _, v in scalars(unit.result) if isinstance(v, str) and len(v.split()) > 2]
        unit.weak = {t for t in vocabulary - set(unit.strong) if any(_mentions(text, t) for text in texts)}
    return units


def _emails(unit: Unit) -> set[str]:
    return {t for t in unit.tokens if EMAIL.match(t)}


def _conflict(anchor: Unit, other: Unit) -> str | None:
    """Does this record belong to somebody else? Another e-mail address, or another value in a field that both hold."""
    mine, theirs = _emails(anchor), _emails(other)
    if mine and theirs and mine.isdisjoint(theirs):
        return f"{other.tool} belongs to {sorted(theirs)}, not to {sorted(mine)}"
    for kind, fields in _fields(anchor).items():
        values = _fields(other).get(kind)
        if values and values.isdisjoint(fields) and not (anchor.args and kind in map(snake, anchor.args)):
            return f"{other.tool} has another {kind} ({sorted(values)}) than the message ({sorted(fields)})"
    return None


def _fields(unit: Unit) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for tok, names in unit.strong.items():
        for name in names:
            found.setdefault(name, set()).add(tok)
    return found


def _id_pairs(node: dict[str, Any], names: set[str]) -> set[tuple[str, str]]:
    return {(k, str(v).casefold()) for k, v in node.items()
            if not isinstance(v, (dict, list, bool)) and _is_id(k, names) and v not in (None, "")}


def _groups(units: list[Unit], names: set[str]) -> set[str]:
    """Id fields that many records share, such as the customer's e-mail: two records with the same value there and
    different values in another id field are two records of one owner."""
    pairs = [_id_pairs(node, names) for u in units for _, node in nodes(u.result)]
    groups: set[str] = set()
    for one in pairs:
        for other in pairs:
            for key in one & other:
                if any(k != key[0] and any(k == j for j, _ in other) and (k, v) not in other for k, v in one):
                    groups.add(key[0])
    return groups


def identity(node: dict[str, Any], names: set[str], groups: set[str]) -> frozenset[tuple[str, str]]:
    """What names this very record: its own ids, not the ones that it shares with its owner's other records."""
    return frozenset(p for p in _id_pairs(node, names) if p[0] not in groups)


def _disagreements(units: list[Unit], names: set[str]) -> list[tuple[tuple[str, str], str, tuple[Unit, dict[str, Any]], tuple[Unit, dict[str, Any]]]]:
    """The same record twice, with different values: discovery itself contradicts itself (a copy that was read before the
    practice copy changed, for example)."""
    groups, seen, found = _groups(units, names), {}, []
    for unit in units:
        for _, node in nodes(unit.result):
            key = identity(node, names, groups)
            if not key:
                continue
            first, old = seen.setdefault(key, (unit, node))
            if old is not node:
                for name in old.keys() & node.keys():
                    if not isinstance(node[name], (dict, list)) and not isinstance(old[name], (dict, list)) and node[name] != old[name]:
                        found.append((sorted(key)[0], name, (first, old), (unit, node)))
    return found


def _reconcile(units: list[Unit], names: set[str]) -> tuple[list[str], list[str]]:
    """The copy that a service gave for the record's own id wins over a copy inside a list. Two copies of equal standing cannot be
    settled, and the bundle is refused. Returns what was reconciled and what could not be."""
    done, open_ = [], []
    for (field_, value), name, (ua, na), (ub, nb) in _disagreements(units, names):
        own = [u for u in (ua, ub) if any(str(v).casefold() == value for v in u.args.values())]
        if len(own) != 1:
            open_.append(f"{field_} {value} says {name} = {na[name]!r} in {ua.tool} and {nb[name]!r} in {ub.tool}")
            continue
        right, wrong = (na, nb) if own[0] is ua else (nb, na)
        done.append(f"{field_} {value}: {name} was {wrong[name]!r} in {(ub if own[0] is ua else ua).tool}, it is {right[name]!r} in {own[0].tool}")
        wrong[name] = right[name]
    return list(dict.fromkeys(done)), list(dict.fromkeys(open_))


def build_bundles(tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]], mold: dict[str, Any]) -> BundleSet:
    """One bundle for each answer that an event leads to. Generic: it uses only the schemas, the events and the values."""
    names = id_names(tools, mold)
    units = _units(tools, samples, names)
    events = [e for e in mold.get("events") or [] if e.get("kind") != "approval.decided" and isinstance(e.get("payload"), dict)]
    keys = {snake(k) for e in events for k in e["payload"]}
    anchors = [u for u in units if (needed := tools[u.tool]["input_schema"].get("required") or [])
               and {snake(n) for n in needed} <= keys and set(needed) <= set(u.args)]
    result = BundleSet()
    reach: dict[int, dict[int, str | None]] = {}
    for anchor in anchors:
        seen, queue, held = {anchor.n}, [anchor], {}
        while queue:
            here = queue.pop()
            for other in units:
                if other.n in seen or other.n in {a.n for a in anchors} or not (here.tokens & other.tokens):
                    continue
                seen.add(other.n)
                if reason := _conflict(anchor, other):
                    held[other.n] = reason
                    continue
                held[other.n] = None
                queue.append(other)
        reach[anchor.n] = held
    for first in anchors:  # one record claimed by two senders who have nothing in common
        for second in anchors:
            if first.n < second.n and not (first.tokens & second.tokens):
                for n in {m for m, r in reach[first.n].items() if r is None} & {m for m, r in reach[second.n].items() if r is None}:
                    reason = f"{units[n].tool} could belong to {first.args} or to {second.args}"
                    reach[first.n][n] = reach[second.n][n] = reason
                    result.refused.append({"records": [first.tool, units[n].tool], "reason": reason})
    claimed = {n for held in reach.values() for n, r in held.items() if r is None}
    for number, anchor in enumerate(anchors, 1):
        owned = [units[n] for n, r in sorted(reach[anchor.n].items()) if r is None]
        for n, reason in reach[anchor.n].items():
            if reason:
                result.refused.append({"records": [anchor.tool, units[n].tool], "reason": reason})
        reference = [u for u in units if u.n != anchor.n and u.n not in reach[anchor.n] and u.n not in claimed
                     and u.n not in {a.n for a in anchors} and _conflict(anchor, u) is None]
        copies = [Unit(u.n, u.tool, copy.deepcopy(u.args), copy.deepcopy(u.result), u.strong, u.weak, role, "")
                  for role, group in (("anchor", [anchor]), ("owned", owned), ("shared", reference)) for u in group]
        reconciled, problems = _reconcile([u for u in copies if u.role != "shared"], names)
        if problems:
            result.refused.append({"records": [anchor.tool], "reason": "; ".join(problems)[:400]})
            continue
        result.reconciled += [f"B{number}: {note}" for note in reconciled]
        used: dict[str, int] = {}
        for unit in copies:
            used[unit.tool] = used.get(unit.tool, 0) + 1
            unit.slot = unit.tool if used[unit.tool] == 1 else f"{unit.tool}_{used[unit.tool]}"
        wanted = {snake(n) for n in anchor.args}
        kinds = [e["kind"] for e in events if wanted <= {snake(k) for k in e["payload"]}]
        payload = {k: anchor.args[a] for e in events if e["kind"] in kinds for k in e["payload"] for a in anchor.args if snake(k) == snake(a)}
        party = sorted(t for t in anchor.strong if EMAIL.match(t))
        result.bundles.append(Bundle(f"B{number}", copies, kinds, payload, party))
    return result


# --- placeholders ----------------------------------------------------------------------------------------------------------


def dig(value: Any, path: list[str]) -> Any:
    for part in path:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            raise KeyError(part)
    return value


def resolve(bundle: Bundle, name: str) -> Any:
    """The value of a placeholder. It must come from the sender's own records of this bundle, and it must be one value."""
    if "." in name:
        slot, _, path = name.partition(".")
        unit = bundle.unit(slot)
        if unit is None:
            raise BundleError(f"{{{name}}}: this bundle has no record {slot!r}; its records are {[u.slot for u in bundle.mine]}")
        if unit.role == "shared":
            raise BundleError(f"{{{name}}}: {slot} is shared reference data, not a record of the sender")
        try:
            value = dig(unit.result, path.split("."))
        except KeyError as error:
            fields = sorted({".".join(p) for p, _ in scalars(unit.result)})
            raise BundleError(f"{{{name}}}: {slot} has no field {error.args[0]!r}; its fields are {fields[:20]}") from None
        if isinstance(value, (dict, list)):
            raise BundleError(f"{{{name}}} is not a single value")
        return value
    found: dict[str, tuple[Any, str]] = {}
    for unit in bundle.mine:
        for path, node in nodes(unit.result):
            if name in node and not isinstance(node[name], (dict, list)):
                found.setdefault(json.dumps(node[name]), (node[name], unit.slot))
    if not found:
        known = sorted({k for u in bundle.mine for _, n in nodes(u.result) for k, v in n.items() if not isinstance(v, (dict, list))})
        raise BundleError(f"{{{name}}}: no record of the sender in bundle {bundle.id} has a field {name!r}; the fields are {known[:30]}")
    if len(found) > 1:
        where = ", ".join(f"{{{slot}.{name}}} = {value!r}" for value, slot in found.values())
        raise BundleError(f"{{{name}}} is ambiguous in bundle {bundle.id}: {where}; write the one that you mean")
    return next(iter(found.values()))[0]


def render(value: Any, bundle: Bundle, used: set[str] | None = None) -> Any:
    """Replace placeholders everywhere. A string that is only a placeholder keeps the type of its value."""
    if isinstance(value, str):
        whole = PLACEHOLDER.fullmatch(value.strip())
        if whole:
            used is not None and used.add(whole[1])
            return resolve(bundle, whole[1])

        def put(match: re.Match[str]) -> str:
            used is not None and used.add(match[1])
            return str(resolve(bundle, match[1]))

        text = PLACEHOLDER.sub(put, value)
        return text
    if isinstance(value, list):
        return [render(v, bundle, used) for v in value]
    if isinstance(value, dict):
        return {k: render(v, bundle, used) for k, v in value.items()}
    return value


def literal_values(template: Any, bundle: Bundle) -> list[str]:
    """Record values that the examiner wrote itself instead of a placeholder."""
    texts = [PLACEHOLDER.sub(" ", s) for s in _strings(template)]
    values = {t for u in bundle.mine for t in u.tokens}
    return sorted(v for v in values if any(_mentions(text, v) for text in texts))


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


# --- variants --------------------------------------------------------------------------------------------------------------


def seen_values(name: str, samples: list[dict[str, Any]], tools: dict[str, dict[str, Any]]) -> set[Any]:
    """Values that a field of this name really has: in the samples, or listed by the service's own schema."""
    found = {v for s in real_answers(samples) for p, node in nodes(s["result"]) for k, v in node.items()
             if k == name and isinstance(v, (str, int)) and not isinstance(v, bool)}
    for tool in tools.values():
        schema = json.dumps(tool.get("output_schema") or {})
        for match in re.finditer(rf'"{re.escape(name)}": \{{[^{{}}]*"enum": (\[[^\]]*\])', schema):
            found.update(json.loads(match[1]))
    return found


def vary(bundle: Bundle, operations: Any, samples: list[dict[str, Any]], tools: dict[str, dict[str, Any]],
         names: set[str]) -> tuple[Bundle, list[dict[str, Any]]]:
    """A situation that no sample shows: one field changed, in every copy of the record, with every id intact.
    Returns the new bundle and what was changed."""
    if operations in (None, []):
        return bundle, []
    if not isinstance(operations, list) or len(operations) > MAX_VARIANTS or not all(isinstance(o, dict) for o in operations):
        raise BundleError(f'"vary" must be a list of at most {MAX_VARIANTS} changes, each {{"record", "field", "op", ...}}')
    varied, changes = bundle.copy(), []
    for number, step in enumerate(operations, 1):
        at = f"change {number}"
        unit = varied.unit(str(step.get("record")))
        op, path = step.get("op"), str(step.get("field") or "").split(".")
        if unit is None or unit.role == "shared":
            raise BundleError(f"{at}: {step.get('record')!r} is not a record of the sender; they are {[u.slot for u in varied.mine]}")
        if op not in OPERATIONS:
            raise BundleError(f"{at}: op must be one of {list(OPERATIONS)}")
        try:
            node, leaf = dig(unit.result, path[:-1]), path[-1]
            old = dig(node, [leaf])
        except KeyError as error:
            raise BundleError(f"{at}: {unit.slot} has no field {step.get('field')!r} (stopped at {error.args[0]!r})") from None
        if not isinstance(node, dict) or isinstance(old, (dict, list)):
            raise BundleError(f"{at}: {step.get('field')!r} is not a single field")
        if token(leaf, old, names) is not None or _is_id(leaf, names) or leaf in unit.args:
            raise BundleError(f"{at}: {leaf} identifies a record, and every id stays as it is")
        if op == "shift_days":
            by = step.get("by")
            if not isinstance(by, int) or isinstance(by, bool) or not 0 < abs(by) <= SHIFT_LIMIT:
                raise BundleError(f"{at}: shift_days needs a whole number of days in by, not 0 and at most {SHIFT_LIMIT}")
            new = _shift(old, by, at, leaf)
        elif op == "set_flag":
            if not isinstance(old, bool) or not isinstance(step.get("value"), bool):
                raise BundleError(f"{at}: set_flag needs a true or false field and a true or false value; {leaf} is {old!r}")
            new = step["value"]
        elif op == "clear":
            if old is None:
                raise BundleError(f"{at}: {leaf} is already empty")
            new = None
        elif op == "shift_amount":
            by = step.get("by")
            if isinstance(old, bool) or not isinstance(old, (int, float)) or isinstance(by, bool) or not isinstance(by, (int, float)) or by == 0:
                raise BundleError(f"{at}: shift_amount needs a numeric field and a number in by; {leaf} is {old!r}")
            new = old + by
            if new <= 0:
                raise BundleError(f"{at}: {leaf} would become {new}, which is not positive")
        else:
            value, known = step.get("value"), seen_values(leaf, samples, tools)
            if value not in known or value == old:
                raise BundleError(f"{at}: set_seen needs another value that {leaf} really has: {sorted(map(str, known - {old}))[:12]}")
            new = value
        count = _change(varied, unit, node, leaf, old, new, names)
        changes.append({"record": unit.slot, "field": step["field"], "op": op, "from": old, "to": new, "copies": count,
                        **({"by": step["by"]} if "by" in step else {})})
    return varied, changes


def _shift(old: Any, by: int, at: str, leaf: str) -> str:
    if not isinstance(old, str):
        raise BundleError(f"{at}: shift_days needs a date field; {leaf} is {old!r}")
    try:
        if DATE.match(old) and len(old) == 10:
            return (date.fromisoformat(old) + timedelta(days=by)).isoformat()
        stamp = datetime.fromisoformat(old.replace("Z", "+00:00"))
        text = (stamp + timedelta(days=by)).isoformat()
        return text.replace("+00:00", "Z") if old.endswith("Z") else text
    except ValueError:
        raise BundleError(f"{at}: {leaf} = {old!r} is not a date") from None


def _change(bundle: Bundle, unit: Unit, node: dict[str, Any], leaf: str, old: Any, new: Any, names: set[str]) -> int:
    """Set the field in this record and in every other copy of the same record (the same ids of its own, the same old value)."""
    groups = _groups(bundle.mine, names)
    mine = identity(node, names, groups)
    node[leaf] = new
    count = 1
    for other in bundle.mine:
        for _, copy_ in nodes(other.result):
            if copy_ is node or leaf not in copy_ or copy_[leaf] != old:
                continue
            theirs = identity(copy_, names, groups)
            if mine and theirs and (mine <= theirs or theirs <= mine):
                copy_[leaf] = new
                count += 1
    return count


# --- the ceiling of a payment ----------------------------------------------------------------------------------------------


def paid(bundle: Bundle) -> float | None:
    """The most that the sender has paid, as far as the records say: the largest amount-like number. None if no record says."""
    amounts = [v for u in bundle.mine for p, v in scalars(u.result)
               if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 and MONEY.search(_name(p))
               and not re.search(r"refund|limit|late|per_", _name(p), re.I)]
    return max(amounts) if amounts else None
