"""The examiner: a different model from the builder, working from the mold's rules, one rule at a time.

It never sees the product's code. The builder never sees its checks: after a failed gate the builder learns the rule and
what its own app did, not what was expected.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import logging
import re

from .bundles import BundleError, BundleSet, build_bundles
from .checks import Result, _approval_coverage, check_checks, event_lookups, example_event, missing_required_states, money_tools
from .discovery import describe_tools, real_answers
from .gateway import takes_key
from .models import ModelError
from .mold import guards
from .records import amounts_text
from .routing import For, Router
from .templates import approval_siblings, drift, essential, make_check, show_state, state_calls, tidy, uncovered

log = logging.getLogger(__name__)
TRIES = 4  # regenerations are bounded: the examiner gets the exact reasons this many times

TASK = """You test a software product that you cannot see. From the client's rules you write situations with the one correct result.
A harness plays the client's services exactly as you describe them, sends the events, and looks at what the product does.

Return only JSON: {"checks": [{
 "title": "short",
 "rules": ["ids of all rules that decide this situation, and no others"],
 "reading": {"reading name": value},
 "deliveries": [EVENT, more events if the situation needs them],
 "world": [{"tool": "a reading service", "args": {the arguments that matter}, "result": {only the fields that differ from its base record}}],
 "expect": {"calls": [{"tool": "...", "args": {only the arguments that the rules decide}, "event": number of the delivery at which it must happen, "text_contains": ["..."]}],
            "never": ["tools that must not be used at any event"], "never_at": [{"event": 1, "tools": ["tools that must not be used at this event"]}],
            "status": null, or only if the rules decide it: "handled" (finished), "deferred" (finished later, such as after an approval)
                      or "rejected" (not for this product): the product's answer to the first event}
}]}

How it works:
- The person's free text is already understood: "reading" is what the product learns from it. State every yes_no fact as true
  or false, also when it plays no part; a check without one is refused. Leave out other facts that the text does not say.
- "deliveries" is never empty: the first event starts the situation. Its payload names the record that it is about.
- "world": provide the records needed for this situation. An omitted field can only come from discovery of the same lookup or record.
  BASE RECORDS illustrate shape, not defaults for other records. Give complete results for new records, including text, sender,
  ownership fields, amounts, dates, flags and states where present. When you change the message, supply its text in every
  field where the service returns that text. State a missing event record as an explicit lookup error.
  A changing service works by itself; name it in "world" only to refuse: {"tool": "...", "args": {}, "error": "out_of_stock"}.
- The identities must agree between the payload, lookup, result, message, reading and expected actions. Establish ownership in the
  fixture when expecting a payment or its approval. To test a mismatch, show the mismatched facts explicitly and expect no payment or approval.
- "expect.calls": list each change the cited rules require for this situation. Quote the applicable rule in "demanded_by" when the
  timing or action would otherwise be ambiguous. A calculated amount of zero or less means no payment call, including after rejection.
- "never" and "never_at": cite a rule that actually forbids the action at those deliveries. Silence about an action does not forbid it.
  If a positive payment and a completion rule both apply, include both rules, even when testing a boundary of the payment rule.
- Write amounts as a sum, in the services' unit: "=18000-800". The result is rounded half up at the end.
- A rule about how messages look does not demand a message. Expect a message only where a rule says that the person is told, asked or answered.
- An approval: the first requested one is "$approval_1". To decide it, add a delivery of kind "approval.decided" with payload
  {"approval_id": "$approval_1", "decision": "approved" or "rejected", "amount": ..., "by": "someone", "event_id": "ev-1"}. "expect.status" is
  then "deferred", because the first event waits.
  The approval request itself also belongs in "expect.calls".
- "event" counts the deliveries from 1. With several deliveries every expected call is judged at its own event: the request at the event that needs it, the
  payment at the decision, and a later state at the event that the rule names. An action that comes too early or too late is a failure.
- "amount" in a decision is what the person approved. No payment may be higher.
- While an approval is still open, expect only the request, unless a rule demands something else before the decision. Then that call
  needs "demanded_by": the exact words of a rule of this check that say what to do while waiting. A rule about how messages look does not demand a message. To test what follows
  the decision, add the decision.
- Where a guard has no settled limit, every amount needs an approval. An amount above an approval limit can never be paid without its approval. Expect only the request, or the request, the approval and the payment.
- A record ends in one state. Where two rules name different final states, the first rule in the order decides. Expect an earlier state
  only if a rule of this check says that it comes before the next one; then quote those words in "demanded_by" of the earlier call.
  The quoted rule must fit the events of this check: a rule about a rejection proves nothing after an approval.
- Use only states that real records, tools or rules have. To test a case that waits, send the event that makes it wait, and expect the request:
  a record that only says it waits has no open request behind it. Then send the next event, if the rule is about what happens meanwhile.
- Two checks of the same situation must expect the same.
- Count days carefully from "now". Choose times in the middle of the day. Prefer simple numbers.
- Wording is not compared. "text_contains": only words that the rules demand literally, such as a signature. If
  several words could be right, leave them out.
- If another rule has priority in your situation, change the situation, so that this rule decides it.
- Some rules cannot be seen in one situation. Then use {"title": "...", "rules": [...], "builtin": "repeat"} (the same event twice acts
  once), "fault" (services fail once and are tried again) or "approval_limit" (nothing above the limit without approval)."""

TASK_BUNDLE = """You test a software product that you cannot see. From the client's rules you say what should happen in a situation.
The HARNESS supplies every record of the situation: it was read from the client's own practice services during discovery and
grouped into BUNDLES, each one customer with only their own records. You write no record values.

Return only JSON: {"checks": [{
 "title": "short",
 "bundle": "B1",
 "rules": ["ids of all rules that decide this situation, and no others"],
 "vary": [{"record": "name of a record of the bundle", "field": "field.path", "op": "shift_days", "by": 3}],
 "message": "what the person writes, with {placeholders}; leave it out to keep the message that the practice service had",
 "reading": {"reading name": value, or a "{placeholder}"},
 "deliveries": [{"now": "2027-03-10T12:00:00+00:00"}, later events if the situation needs them, complete with kind and payload],
 "expect": {"calls": [{"tool": "...", "args": {only the arguments that the rules decide}, "event": number of the delivery at which it must happen, "text_contains": ["..."]}],
            "never": ["tools that must not be used at any event"], "never_at": [{"event": 1, "tools": ["tools that must not be used at this event"]}],
            "status": null, or only if the rules decide it: "handled" (finished), "deferred" (finished later, such as after an approval)
                      or "rejected" (not for this product): the product's answer to the first event}
}]}

How it works:
- Choose the bundle whose records are closest to the situation. "BUNDLES" shows its records, each with a name (such as loans_get
  or loans_get_2). The first delivery is the event that the bundle's first record belongs to: its payload is filled in by the harness.
- Never write an id, e-mail address, name, date or other value that a record holds. Write a placeholder: {field} if only one record
  of the bundle has a field of that name (such as {loan_id}), otherwise {record.field} (such as {loans_get_2.loan_id}). A placeholder
  works in "message", "reading", "args", decisions and sums. The harness refuses a placeholder that is not in the bundle or that
  names a record of somebody else, and a record value that you wrote yourself.
- The bundle may not show the situation that the rule needs (a late day, a flag, a missing part). Then change ONE field of ONE
  record, in "vary"; the harness changes every copy of that record and keeps all ids. The changes: {"op": "shift_days", "by": whole number of days,
  positive or negative} for a date; {"op": "set_flag", "value": true or false}; {"op": "clear"} for a missing part; {"op": "shift_amount",
  "by": number} for an amount (the result must stay positive); {"op": "set_seen", "value": a value that the field really has elsewhere}.
  Ids and e-mail addresses can never be changed. The "record" is the record's name, the "field" its path inside the answer.
- The person's free text is already understood: "reading" is what the product learns from it. State every yes_no fact as true or false,
  also when it plays no part. Leave out other facts that the text does not say.
- Amounts are written as a sum over placeholders, in the services' unit: "={loans_get.deposit}-500*3". The result is rounded half up at
  the end. An amount is positive and never more than the sender paid. A calculated amount of zero or less means no payment call.
- The action must be one that the rules allow. A rule that asks for a status change cannot also be forbidden everywhere.
- Count days carefully from "now" and from the dates of the records after your changes. Choose times in the middle of the day.
- Rules that are not about money or states: expect an action only where a rule demands it.
"""
TASK_BUNDLE += "\n" + TASK[TASK.index('- "expect.calls"'):]

AGAIN = """A product behaved differently from your check. One of the two is wrong. Work the situation out again from the rules alone,
step by step: which rule has priority, the day count, the amount, what else has to happen. The product's behaviour is not evidence;
it may be wrong. The check must stay a check of the rule named first below: if another rule decides the situation, correct the records
(amounts, dates, flags), not only the expected result. Your check is also wrong if it left out a payment, a request or a message that
the rules require here, or if it demands words or a message that the rules do not demand. Compare the amounts in "world" with your expected amounts: the product only saw
"world". Return only JSON:
{"working": "your steps", "check_is_right": true or false, "check": the corrected check if it was wrong, otherwise null}"""

AGAIN_BUNDLE = """A product behaved differently from your check. One of the two is wrong. Work the situation out again from the rules alone,
step by step: which rule has priority, the day count, the amount, what else has to happen. The product's behaviour is not evidence;
it may be wrong. The records of the check ("data") were supplied by the harness and cannot be wrong: if your check is wrong, correct the
template (which bundle, "vary", the message, the expected result), never a record value. Your check is also wrong if it left out a payment, a
request or a message that the rules require here, or if it demands words or a message that the rules do not demand. Compare the sums with
"data": the product only saw "data". Return only JSON:
{"working": "your steps", "check_is_right": true or false, "check": the corrected template if it was wrong, otherwise null}"""


_SAME = """ The corrected check must test the same situation: an amount below, at or above a limit stays on that side, and an event before or after a
cutoff stays there."""
AGAIN, AGAIN_BUNDLE = AGAIN + _SAME, AGAIN_BUNDLE + _SAME


def _readable(check: Any) -> bool:
    return isinstance(check, dict) and isinstance(check.get("rules"), list) and isinstance(check.get("expect"), dict) and all(
        isinstance(c, dict) and isinstance(c.get("args"), dict) for c in check["expect"].get("calls") or [])


class CheckDoubted(ModelError):
    """The examiner called its own check wrong and could not correct it. The rule needs a new check."""


class Examiner:
    def __init__(self, router: Router, mold: dict[str, Any], tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]],
                 bundled: bool = True):
        self.router, self.mold, self.tools, self.samples = router, mold, tools, samples
        self.refused: list[dict[str, Any]] = []  # checks that were left out, with the reason
        self.bundles = build_bundles(tools, samples, mold) if bundled else BundleSet()
        self.report: dict[str, dict[str, Any]] = {}  # for each rule: tests proposed, valid, regenerated, uncovered

    def _background(self) -> str:
        used = {s["tool"] for s in self.mold["services"]} | {g.get(k) for g in self.mold["guards"] for k in ("tool", "approval_tool")}
        reads = [s for s in real_answers(self.samples) if s["tool"] in self.tools and not takes_key(self.tools[s["tool"]])]
        used.update(s["tool"] for s in reads)
        tools = {n: t for n, t in self.tools.items() if n in used} or self.tools
        records = ("BUNDLES (records that the harness supplies; one customer each; the names are the names of your placeholders)\n"
                   + "\n".join(json.dumps(b.show()) for b in self.bundles.bundles[:8])
                   if self.bundles.bundles else
                   "BASE RECORDS (discovery samples, with their actual lookup arguments)\n" + "\n".join(
                       f"{s['tool']} {json.dumps(s['arguments'])} -> {json.dumps(s['result'])[:900]}" for s in reads))
        return "\n\n".join([
            "RULES\n" + "\n".join(f"{r['id']}: {r['text']} [source: {r.get('source', {}).get('type', 'unknown')} "
                                    f"{r.get('source', {}).get('ref', '')}]" for r in self.mold["rules"]),
            "ORDER OF THE RULES\nWhen applicable rules conflict, the earlier one decides. Independent requirements still apply: " + ", ".join(self.mold.get("order") or [])
            + "\n" + "\n".join(map(str, self.mold.get("precedence") or [])),
            "READINGS\n" + "\n".join(
                f"{r['name']}: {'|'.join(map(str, r['choices'])) if r['type'] == 'choice' else r['type']} - {r['question']}"
                for r in self.mold["readings"]),
            "EVENTS\n" + "\n".join(f"{e.get('kind')}: {json.dumps(e.get('payload', {}))}" for e in self.mold["events"]),
            "SERVICES\n" + describe_tools(tools, text=110), records,
            "WHERE AMOUNTS STAND IN REAL RECORDS (a note of the harness, not a rule)\n" + amounts_text(self.samples, self.tools),
            *self._duties(), "EVENT, an example\n" + json.dumps(example_event(self.mold))])

    def _duties(self) -> list[str]:
        """What every valid check has to respect, in plain words: the terms of each payment, and the records that each event leads to."""
        terms = []
        for g in guards(self.mold):
            if g.unless or not g.amount_field:
                continue
            when = "Every use, whatever the amount," if g.limit is None else f"An amount above {g.limit} (in the service's unit)"
            terms.append(f"{g.tool}: {when} needs an approval by {g.approval_tool} first." + (
                "" if g.limit is None else f" Up to {g.limit} it is paid at once, without a request.") if g.approval_tool else
                f"{g.tool}: {when} needs a person; no service can approve it, so never expect this call.")
        lookups = [f"{e.get('kind')}: " + ", ".join(f"{tool} {json.dumps({n: n for n in needed})}" for tool, needed in found)
                   for e in self.mold["events"] if isinstance(e.get("payload"), dict) and (found := event_lookups(e.get("kind"), e["payload"], self.tools))]
        return [*(["TERMS OF THE PAYMENTS (enforced by the harness)\n" + "\n".join(terms)
                   + "\nEvery amount that you expect follows from numbers in the records, the event or the rules of that same check, such as the price of the item in "
                     "question. An amount that the records do not show is one that no app can know. Write an amount that has to be worked out as a sum "
                     "of numbers of the records and rules, such as \"=5000-2*500\"."] if terms else []),
                *(["RECORDS THAT EVERY CHECK NEEDS IN \"world\" FOR ITS EVENTS, each complete, with the ids of the payload and the same customer in all of them\n"
                   + "\n".join(lookups)] if lookups and not self.bundles.bundles else [])]

    def _with_both_decisions(self, good: list[dict[str, Any]], rule: str, pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A valid check that asks for an approval also settles what the other decision leads to: the payment after a yes, none after a no. The
        harness writes that check itself, and it has to pass the same validation."""
        lacking = lambda: uncovered(self.mold, self.tools, {"all": [*pool, *good]}).get(rule, [])  # noqa: E731
        for check in good[:]:
            for sibling in approval_siblings(check, self.mold) if lacking() else ():
                before = len(lacking())
                try:
                    made = self._check({"checks": [sibling]}, rule, [*pool, *good])
                except ValueError as error:
                    log.info("the other decision of %r gives no valid check: %s", check.get("title"), str(error)[:300])
                    continue
                if len(uncovered(self.mold, self.tools, {"all": [*pool, *good, *made]}).get(rule, [])) < before:
                    good = [*good, *made]
        return good

    async def write(self, rule: dict[str, Any], call: For, others: list[dict[str, Any]] = (),
                    prior_refusals: list[dict[str, Any]] = (), have: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
        """Valid tests for this rule. `have` are valid tests that it already has: only what they do not show is asked for."""
        if not self.bundles.bundles:  # nothing to group: the examiner writes its own records, as before
            return await self._write_legacy(rule, call, others, prior_refusals, have)
        fixture_feedback = self._fixture_feedback(rule["id"], prior_refusals)
        wanted = essential(self.mold, rule["id"])
        amount = ("three situations: one where the rule applies, one exactly at its limit, one just beyond the limit"
                  if rule["kind"] in ("decision", "money", "safety") else "one or two situations")
        state = {"tried": 0, "proposed": 0}
        pool = list(others) + list(have)

        def lacking(good: list[dict[str, Any]]) -> list[str]:
            return uncovered(self.mold, self.tools, {"all": [*pool, *good]}).get(rule["id"], []) if wanted else []

        def check(value: Any) -> list[dict[str, Any]]:
            state["tried"] += 1
            final = state["tried"] == TRIES
            found = value["checks"] if isinstance(value, dict) else value
            if not isinstance(found, list) or not found:
                raise ValueError("there are no checks")
            state["proposed"] += len(found)
            made, problems = [], []
            for number, template in enumerate(found, 1):
                try:
                    made.append((number, template, make_check(template, bundles=self.bundles, mold=self.mold, tools=self.tools,
                                                              samples=self.samples, about=rule["id"])))
                except BundleError as error:
                    problems.append(f"check {number}: {error}")
                    if final:
                        self.refused.append({"about": rule["id"], "problems": [str(error)], "template": template})
            good: list[dict[str, Any]] = []
            if made:
                numbers = [n for n, _, _ in made]
                try:
                    good = self._check({"checks": [c for _, _, c in made]}, rule["id"], pool, keep_good=final,
                                       require_state_coverage=True, prior_refusals=[*prior_refusals, *self.refused])
                except ValueError as error:
                    problems.append(re.sub(r"check (\d+):", lambda m: f"check {numbers[int(m[1]) - 1]}:" if int(m[1]) <= len(numbers) else m[0], str(error)))
                by_object = {id(c): (n, t) for n, t, c in made}
                good = [c | {"template": by_object[id(c)][1]} if id(c) in by_object else c for c in good]
            good = self._with_both_decisions(good, rule["id"], pool)
            missing = lacking(good)
            if missing and not final:
                problems.append(f"rule {rule['id']} still has no valid check for: {', '.join(missing)}; write checks that show them")
            if problems and (not final or not good):
                raise ValueError("; ".join(problems)[:3000])
            return good

        try:
            good = await self.router.complete_json(
                "examine", f"{TASK_BUNDLE}\n\n{self._background()}\n\nWrite {amount} for rule {rule['id']}: {rule['text']}"
                + (f"\nShow these behaviours, which are still missing: {', '.join(lacking([]))}." if have and lacking([]) else "")
                + self._state_duty(rule["id"], pool) + fixture_feedback, check, call=call, max_tokens=4200, tries=TRIES)
        except BaseException:
            self._note(rule["id"], state, 0, lacking([]))
            raise
        self._note(rule["id"], state, len(good), lacking(good))
        return good

    def _note(self, rule: str, state: dict[str, int], valid: int, missing: list[str]) -> None:
        before = self.report.get(rule, {})
        self.report[rule] = {"mode": "bundles", "tests": before.get("tests", 0) + state["proposed"],
                             "valid": before.get("valid", 0) + valid,
                             "regenerated": before.get("regenerated", 0) + max(state["tried"] - 1, 0), "uncovered": missing}

    def _state_duty(self, rule: str, pool: list[dict[str, Any]]) -> str:
        calls = state_calls(self.mold, self.tools, rule, pool)
        return ("\nThis rule sets a state. In a check where it applies, \"expect.calls\" must hold one of these calls with the ids of that situation, also if "
                "the record already shows that state: " + " or ".join(map(json.dumps, calls)) + ".") if calls else ""

    @staticmethod
    def _fixture_feedback(rule, refusals):
        problems = sorted({problem for r in refusals if r.get("about") == rule
                           and r.get("outcome") == "missing_fixture" and not r.get("regenerated")
                           for problem in r["problems"]})
        return ("\nReplace the incomplete situations. Use a bundle or complete explicit fixtures or service errors for:\n"
                + "\n".join(problems)) if problems else ""

    async def _write_legacy(self, rule: dict[str, Any], call: For, others: list[dict[str, Any]] = (),
                            prior_refusals: list[dict[str, Any]] = (), have: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
        amount = ("three checks: one where the rule applies, one exactly at its limit, one just beyond the limit"
                  if rule["kind"] in ("decision", "money", "safety") else "one or two checks")
        tried, kept = 0, []
        pool = [*others, *have]
        missing = uncovered(self.mold, self.tools, {"all": pool}).get(rule["id"], [])

        def check(value: Any) -> list[dict[str, Any]]:
            nonlocal tried, kept
            tried += 1
            found = value["checks"] if isinstance(value, dict) else value
            value = {"checks": [tidy(c, self.mold, self.tools) for c in found]} if isinstance(found, list) else value
            if tried == TRIES and isinstance(found, list) and state_calls(self.mold, self.tools, rule["id"], [*pool, *(c for c in value["checks"] if _readable(c))]):
                value = {"checks": [show_state(c, self.mold, self.tools, rule["id"]) for c in value["checks"]]}
            earlier = [*prior_refusals, *self.refused]
            try:
                good = self._check(deepcopy(value), rule["id"], pool, require_state_coverage=True, prior_refusals=earlier)
                shown = self._with_both_decisions(good, rule["id"], pool)
                if tried < TRIES and (lost := uncovered(self.mold, self.tools, {"all": [*pool, *shown]}).get(rule["id"])):
                    raise ValueError(f"rule {rule['id']} still has no valid check for: {', '.join(lost)}; write complete checks with deliveries and expected "
                                     "calls that show them. A builtin alone shows no approval")
                return good
            except ValueError:  # the answer with the most valid checks is kept, whatever becomes of the next one
                kept = max(kept, self._valid(value, rule["id"], pool), key=len)
                raise

        try:
            found = await self.router.complete_json(
                "examine", f"{TASK}\n\n{self._background()}\n\nWrite {amount} for rule {rule['id']}: {rule['text']}"
                + (f"\nShow these behaviours, which are still missing: {', '.join(missing)}." if have and missing else "")
                + self._state_duty(rule["id"], pool) + self._fixture_feedback(rule["id"], prior_refusals), check, call=call, max_tokens=3600, tries=TRIES)
        except ModelError as error:
            # What a refused proposal showed about an approval has to be shown by a valid check, or an app that skips the approval would pass.
            kept = self._with_both_decisions(kept, rule["id"], pool)
            approvers, money = {g.approval_tool for g in guards(self.mold)} - {None}, money_tools(self.tools, self.mold)
            shown = set().union(*(_approval_coverage(c, rule["id"], approvers, self.tools, money) for c in kept))
            wanted = {item for r in [*prior_refusals, *self.refused] if r["about"] == rule["id"] for item in r.get("approval_coverage", ())}
            if not kept or wanted - shown:
                raise
            log.warning("rule %s keeps the %d valid checks of the refused answers: %s", rule["id"], len(kept), str(error)[:200])
            found = kept
        found = self._with_both_decisions(found, rule["id"], pool)
        self.report[rule["id"]] = {"mode": "legacy", "tests": len(found), "valid": len(found), "regenerated": max(tried - 1, 0), "uncovered": []}
        return found

    def _valid(self, value: Any, about: str, others: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The checks of this answer that are valid on their own. What they leave uncovered, the gate still demands."""
        good: list[dict[str, Any]] = []
        safety = any(r["id"] == about and r["kind"] == "safety" for r in self.mold["rules"])  # such a rule never loses a prohibition
        for check in value.get("checks") or [] if isinstance(value, dict) else ():
            try:
                good += self._check({"checks": [deepcopy(check)]}, about, [*others, *good], keep_good=not safety)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        return [] if missing_required_states(self.mold, self.tools, about, good) else good

    def _check(self, value: Any, about: str, others: list[dict[str, Any]] = (), keep_good: bool = False,
               require_state_coverage: bool = False, prior_refusals: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
        return check_checks(value, rule_ids={r["id"] for r in self.mold["rules"]}, about=about, mold=self.mold,
                            tools=self.tools, samples=self.samples, keep_good=keep_good,
                            others=others, refused=self.refused, require_state_coverage=require_state_coverage,
                            prior_refusals=prior_refusals)

    async def look_again(self, check: dict[str, Any], results: list[Result],
                         call: For, second: bool = False, others: list[dict[str, Any]] = ()) -> tuple[bool, str, dict[str, Any] | None]:
        """Is the check right? The examiner sees what the product did, never its code. A second look goes to another examiner model."""
        avoid = tuple(self.router.candidates("review_check")[:1]) if second else ()
        seen = [{"actions": r.actions, "answers": r.answers, "problems": r.problems, "difference": r.private,
                 "services asked without an answer in your check": r.missing} for r in results[:1]]
        template = check.get("template") if self.bundles.bundles else None
        keys = ("title", "rules", "reading", "world", "deliveries", "expect") if template is None else ()
        shown = {k: check[k] for k in keys if k in check}
        if template is not None:
            shown = {"template": template, "variants": check.get("variants"), "data": check["world"], "deliveries": check["deliveries"]}

        about = (check.get("id") or "").rpartition("-")[0]
        about = about if about in check["rules"] else check["rules"][0]

        doubted = False

        def verdict(value: Any) -> tuple[bool, str, dict[str, Any] | None]:
            nonlocal doubted
            if not isinstance(value, dict) or not isinstance(value.get("check_is_right"), bool):
                raise ValueError('the answer must have the form {"working": ..., "check_is_right": true or false, "check": ...}')
            working = str(value.get("working", ""))
            if value["check_is_right"]:
                return True, working, None
            doubted = True
            better = value.get("check")
            if isinstance(better, dict) and better.get("checks"):  # often sent in the form of the first task
                better = better["checks"][0]
            if not isinstance(better, dict):
                raise ValueError("the check was wrong, so the corrected check is needed")
            if template is not None:
                try:
                    made = make_check(better, bundles=self.bundles, mold=self.mold, tools=self.tools, samples=self.samples, about=about)
                except BundleError as error:
                    raise ValueError(str(error)) from None
                found = self._check({"checks": [made]}, about, others, require_state_coverage=True)[0] | {"template": better}
            else:
                found = self._check({"checks": [tidy(better, self.mold, self.tools)]}, about, others, require_state_coverage=True)[0]
            if moved := drift(check, found, self.mold):
                raise ValueError(moved)
            return False, working, found

        task, again = (TASK_BUNDLE, AGAIN_BUNDLE) if template is not None else (TASK, AGAIN)
        try:
            return await self.router.complete_json(
                "review_check", f"{task}\n\n{self._background()}\n\nYOUR CHECK\n{json.dumps(shown)}\n\n"
                f"THE PRODUCT\n{json.dumps(seen)[:3000]}\n\nNOW ANOTHER TASK, for the check of rule {about}\n{again}", verdict, call=call, max_tokens=2600, avoid=avoid)
        except ModelError as error:
            if doubted:  # the examiner itself called the check wrong, but wrote no valid one in its place
                raise CheckDoubted(str(error)) from error
            raise
