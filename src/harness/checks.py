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
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .apps import AppFailed, AppProcess, note_decision
from .gateway import Gateway, Instance, NotNow, Refusal, approval_id_in, takes_key
from .mold import guards
from .store import Store

AMOUNT = re.compile(r"amount|cents|price|total|credit", re.I)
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
    found = {t for g in guards(mold) for t in (g.tool, g.approval_tool)}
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


def fill(base: Any, given: Any) -> None:
    """The examiner was told: a field that you leave out keeps the value of the base record."""
    if isinstance(base, dict) and isinstance(given, dict):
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
        return [p for key, value in sample.items() for p in
                ([f"{where}{key} is missing"] if key not in given else
                 same_shape(value, given[key], f"{where}{key}.") if value is not None and given[key] is not None else [])]
    if isinstance(sample, list) and sample and isinstance(given, list):
        return [p for item in given for p in same_shape(sample[0], item, where)]
    return []


def check_checks(value: Any, *, rule_ids: set[str], about: str, mold: dict[str, Any], tools: dict[str, dict[str, Any]],
                 samples: list[dict[str, Any]], keep_good: bool = False) -> list[dict[str, Any]]:
    """Raises ValueError with what is wrong in the examiner's answer. At least one check must be decided by the rule `about`;
    the others may show where it ends. With `keep_good`, checks with problems are left out instead, if that is still so."""
    checks = value["checks"] if isinstance(value, dict) else value
    readings = {r["name"]: r for r in mold["readings"]}
    kinds = {e.get("kind") for e in mold["events"]} | {"approval.decided"}
    bases = base_records(samples)
    real = {tool: sample["result"] for tool, sample in bases.items()}
    approvals, rule_texts = {g.approval_tool for g in guards(mold)}, [_plain(r["text"]) for r in mold["rules"]]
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
        if any(c.get("tool") in approvals for c in expect.get("calls") or []) and all(
                d.get("kind") != "approval.decided" for d in check.get("deliveries") or []):
            for call in expect["calls"]:
                words = _plain(call.get("demanded_by"))
                if call.get("tool") not in approvals and (len(words) < 12 or not any(words in text for text in rule_texts)):
                    problems.append(f"{at}: the approval is still open, so {call.get('tool')} is expected only if a rule demands it before "
                                    'the decision; give its exact words in "demanded_by", add the decision, or leave the call out')
        if unknown := [t for t in expect.get("never") or [] if t not in tools]:
            problems.append(f"{at}: unknown tools in never: {unknown}")
        if not expect.get("calls") and not expect.get("never"):
            problems.append(f"{at}: expect needs calls or never")
        if len(problems) > before:
            bad.add(number)
        else:
            add_event_records(check, tools, bases)
        check["expect"] = {"calls": expect.get("calls") or [], "never": expect.get("never") or [], "status": expect.get("status")}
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
        if wanted and result.answers and result.answers[0]["status"] != wanted:
            result.private.append(f"the first answer was {result.answers[0]['status']}, expected {wanted}")


def _actions(store: Store) -> list[dict[str, Any]]:
    return [{"tool": r["tool"], "arguments": json.loads(r["arguments_json"])} for r in store.all(
        "SELECT tool, arguments_json FROM service_calls WHERE idempotency_key IS NOT NULL AND outcome='ok' ORDER BY call_id")]


def _core(actions: list[dict[str, Any]]) -> list[str]:
    """Actions without their wording."""
    return sorted(json.dumps([a["tool"], {k: v for k, v in a["arguments"].items() if not (isinstance(v, str) and " " in v)}],
                             sort_keys=True) for a in actions)


def _calls(actions: list[dict[str, Any]]) -> str:
    return "; ".join(f"{a['tool']}({json.dumps(a['arguments'], ensure_ascii=False)[:400]})" for a in actions) or "nothing"
