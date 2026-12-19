"""Re-express an old check (the examiner wrote the records) as a template (the harness supplies them).

Used by the replay of the archived rehearsals and by the scripted pipeline tests, never by the product: there is no model here
to write templates, so the expected outcome of an old check is kept (rules, readings, events, actions, amounts, status) and
its records are replaced by those of a bundle. Where an old record is self-consistent, the differences between it and the
bundle's record become one-field changes ("vary"). Where it contradicts itself (its id is not the one that it was asked for),
its values are not used: only the outcome is. What cannot be expressed raises Unconvertible, with the reason.
"""

from __future__ import annotations

import copy
import re
from datetime import date
from typing import Any

from harness.approvals import snake
from harness.bundles import DATE, EMAIL, MAX_VARIANTS, Bundle, BundleSet, _is_id, id_names, scalars, token


class Unconvertible(ValueError):
    pass


def _leaves(value: Any) -> dict[tuple[str, ...], Any]:
    return dict(scalars(value))


def _score(old: Any, unit: Any, names: set[str]) -> int:
    new = _leaves(unit.result)
    return sum(1 for p, v in _leaves(old).items() if p in new and new[p] == v and token(p[-1], v, names) is None)


def _consistent(item: dict[str, Any], names: set[str]) -> bool:
    """Does the record answer the lookup that asked for it?"""
    result = item.get("result")
    if not isinstance(result, dict):
        return False
    return all(str(result[k]).casefold() == str(v).casefold() for k, v in item["args"].items() if k in result)


def to_template(check: dict[str, Any], bundles: BundleSet, mold: dict[str, Any], tools: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if check.get("builtin"):
        return {k: check[k] for k in ("title", "rules", "builtin") if k in check}
    names = id_names(tools, mold)
    world, deliveries = check.get("world") or [], check.get("deliveries") or []
    if not bundles.bundles:
        raise Unconvertible("discovery has no bundle")
    first = deliveries[0]["payload"] if deliveries else {}
    anchors = {b.id: b.anchor for b in bundles.bundles}
    bundle, anchor_item = None, None
    for b in bundles.bundles:  # the same message as in discovery
        item = next((w for w in world if w["tool"] == b.anchor.tool and w.get("args") == b.anchor.args), None)
        if item is not None and b.payload.items() <= first.items():
            bundle, anchor_item = b, item
            break
    others = [w for w in world if isinstance(w.get("result"), dict) and _consistent(w, names) and w["tool"] not in {a.tool for a in anchors.values()}]
    if bundle is None:
        best = (-1, None)
        for b in bundles.bundles:
            total = sum(max((_score(w["result"], u, names) for u in b.mine if u.tool == w["tool"]), default=0) for w in others)
            if total > best[0]:
                best = (total, b)
        bundle = best[1]
        anchor_item = next((w for w in world if w["tool"] == bundle.anchor.tool), None)
    if anchor_item is None:
        raise Unconvertible("the old check has no message record")

    mapping: dict[str, str] = {}
    variants: list[dict[str, Any]] = []
    used: set[str] = set()

    def link(item: dict[str, Any], unit: Any) -> None:
        old, new = _leaves(item["result"]), _leaves(unit.result)
        for path, value in old.items():
            tok = token(path[-1], value, names)
            if tok is not None and path in new:
                mapping[str(value)] = f"{{{unit.slot}.{'.'.join(path)}}}"
            elif path in new and value != new[path] and _consistent(item, names) and unit.role != "anchor":
                variants.extend(_vary(unit.slot, path, new[path], value))

    if _consistent(anchor_item, names):
        link(anchor_item, bundle.anchor)
    else:  # the old message record is not the one that was asked for: keep only what the lookup says
        _by_args(anchor_item, bundle.anchor, mapping)
    used.add(bundle.anchor.slot)
    for item in world:
        if item is anchor_item or not isinstance(item.get("result"), dict):
            continue
        candidates = [u for u in bundle.mine if u.tool == item["tool"] and u.slot not in used]
        if not candidates:
            continue
        unit = max(candidates, key=lambda u: (u.args == item["args"], _score(item["result"], u, names)))
        used.add(unit.slot)
        if _consistent(item, names):
            link(item, unit)
        else:  # the old record contradicts its own lookup: keep only what the lookup says
            _by_args(item, unit, mapping)
    for unit in bundle.mine:  # the records of the bundle that the old check names itself
        for path, value in _leaves(unit.result).items():
            if token(path[-1], value, names) is not None:
                mapping.setdefault(str(value), f"{{{unit.slot}.{'.'.join(path)}}}")
    if len(variants) > MAX_VARIANTS:
        raise Unconvertible(f"the old situation differs from every bundle in {len(variants)} fields")

    def sub(value: Any) -> Any:
        if isinstance(value, str):
            for old in sorted(mapping, key=len, reverse=True):
                value = re.sub(rf"(?<![\w-]){re.escape(old)}(?![\w-])", lambda _m, o=old: mapping[o], value, flags=re.I)
            return value
        if isinstance(value, list):
            return [sub(v) for v in value]
        if isinstance(value, dict):
            return {k: sub(v) for k, v in value.items()}
        return value

    text = _text(anchor_item["result"]) if _consistent(anchor_item, names) else None
    template: dict[str, Any] = {"title": check.get("title"), "bundle": bundle.id, "rules": check["rules"], "vary": variants,
                                "reading": sub(check.get("reading") or {}),
                                "deliveries": [{"now": deliveries[0]["now"]}, *sub(deliveries[1:])],
                                "expect": sub({k: check["expect"][k] for k in check["expect"] if k != "status"} | {"status": check["expect"].get("status")})}
    if text and text != _text(bundle.anchor.result):
        template["message"] = sub(text)
    return template


def _by_args(item: dict[str, Any], unit: Any, mapping: dict[str, str]) -> None:
    for key, value in item["args"].items():
        for path in _leaves(unit.result):
            if path[-1] == key:
                mapping[str(value)] = f"{{{unit.slot}.{'.'.join(path)}}}"


def _text(result: Any) -> str | None:
    texts = [v for _, v in scalars(result) if isinstance(v, str) and len(v.split()) > 2]
    return max(texts, key=len) if texts else None


def _vary(slot: str, path: tuple[str, ...], was: Any, now: Any) -> list[dict[str, Any]]:
    where = {"record": slot, "field": ".".join(path)}
    if isinstance(was, bool) and isinstance(now, bool):
        return [where | {"op": "set_flag", "value": now}]
    if now is None and was is not None:
        return [where | {"op": "clear"}]
    if isinstance(was, str) and isinstance(now, str) and DATE.match(was) and DATE.match(now) and len(was) == len(now) == 10:
        return [where | {"op": "shift_days", "by": (date.fromisoformat(now) - date.fromisoformat(was)).days}]
    if isinstance(was, (int, float)) and isinstance(now, (int, float)) and not isinstance(was, bool) and not isinstance(now, bool) and now > 0:
        return [where | {"op": "shift_amount", "by": now - was}]
    return []  # a word or a name that no rule depends on
