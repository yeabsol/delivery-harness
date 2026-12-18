"""The examiner: a different model from the builder, working from the mold's rules, one rule at a time.

It never sees the product's code. The builder never sees its checks: after a failed gate the builder learns the rule and
what its own app did, not what was expected.
"""

from __future__ import annotations

import json
from typing import Any

from .checks import Result, check_checks, example_event
from .discovery import describe_tools, real_answers
from .gateway import takes_key
from .routing import For, Router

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

AGAIN = """A product behaved differently from your check. One of the two is wrong. Work the situation out again from the rules alone,
step by step: which rule has priority, the day count, the amount, what else has to happen. The product's behaviour is not evidence;
it may be wrong. The check must stay a check of the rule named first below: if another rule decides the situation, correct the records
(amounts, dates, flags), not only the expected result. Your check is also wrong if it left out a payment, a request or a message that
the rules require here, or if it demands words or a message that the rules do not demand. Compare the amounts in "world" with your expected amounts: the product only saw
"world". Return only JSON:
{"working": "your steps", "check_is_right": true or false, "check": the corrected check if it was wrong, otherwise null}"""


class Examiner:
    def __init__(self, router: Router, mold: dict[str, Any], tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]]):
        self.router, self.mold, self.tools, self.samples = router, mold, tools, samples
        self.refused: list[dict[str, Any]] = []  # checks that were left out, with the reason

    def _background(self) -> str:
        used = {s["tool"] for s in self.mold["services"]} | {g.get(k) for g in self.mold["guards"] for k in ("tool", "approval_tool")}
        reads = [s for s in real_answers(self.samples) if s["tool"] in self.tools and not takes_key(self.tools[s["tool"]])]
        used.update(s["tool"] for s in reads)
        tools = {n: t for n, t in self.tools.items() if n in used} or self.tools
        return "\n\n".join([
            "RULES\n" + "\n".join(f"{r['id']}: {r['text']} [source: {r.get('source', {}).get('type', 'unknown')} "
                                    f"{r.get('source', {}).get('ref', '')}]" for r in self.mold["rules"]),
            "ORDER OF THE RULES\nWhen applicable rules conflict, the earlier one decides. Independent requirements still apply: " + ", ".join(self.mold.get("order") or [])
            + "\n" + "\n".join(map(str, self.mold.get("precedence") or [])),
            "READINGS\n" + "\n".join(
                f"{r['name']}: {'|'.join(map(str, r['choices'])) if r['type'] == 'choice' else r['type']} - {r['question']}"
                for r in self.mold["readings"]),
            "EVENTS\n" + "\n".join(f"{e.get('kind')}: {json.dumps(e.get('payload', {}))}" for e in self.mold["events"]),
            "SERVICES\n" + describe_tools(tools, text=110),
            "BASE RECORDS (discovery samples, with their actual lookup arguments)\n" + "\n".join(f"{s['tool']} {json.dumps(s['arguments'])} -> {json.dumps(s['result'])[:900]}" for s in reads),
            "EVENT, an example\n" + json.dumps(example_event(self.mold))])

    async def write(self, rule: dict[str, Any], call: For, others: list[dict[str, Any]] = (),
                    prior_refusals: list[dict[str, Any]] = ()) -> list[dict[str, Any]]:
        amount = ("three checks: one where the rule applies, one exactly at its limit, one just beyond the limit"
                  if rule["kind"] in ("decision", "money", "safety") else "one or two checks")
        tried = 0

        def check(value: Any) -> list[dict[str, Any]]:
            nonlocal tried
            tried += 1
            return self._check(value, rule["id"], others, keep_good=tried == 3, require_state_coverage=True,
                               prior_refusals=[*prior_refusals, *self.refused])

        return await self.router.complete_json(
            "examine", f"{TASK}\n\n{self._background()}\n\nWrite {amount} for rule {rule['id']}: {rule['text']}",
            check, call=call, max_tokens=3600)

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
        shown = {k: check[k] for k in ("title", "rules", "reading", "world", "deliveries", "expect") if k in check}

        about = (check.get("id") or "").rpartition("-")[0]
        about = about if about in check["rules"] else check["rules"][0]

        def verdict(value: Any) -> tuple[bool, str, dict[str, Any] | None]:
            if not isinstance(value, dict) or not isinstance(value.get("check_is_right"), bool):
                raise ValueError('the answer must have the form {"working": ..., "check_is_right": true or false, "check": ...}')
            working = str(value.get("working", ""))
            if value["check_is_right"]:
                return True, working, None
            better = value.get("check")
            if isinstance(better, dict) and better.get("checks"):  # often sent in the form of the first task
                better = better["checks"][0]
            if not isinstance(better, dict):
                raise ValueError("the check was wrong, so the corrected check is needed")
            return False, working, self._check({"checks": [better]}, about, others)[0]

        return await self.router.complete_json(
            "review_check", f"{TASK}\n\n{self._background()}\n\nYOUR CHECK\n{json.dumps(shown)}\n\n"
            f"THE PRODUCT\n{json.dumps(seen)[:3000]}\n\nNOW ANOTHER TASK, for the check of rule {about}\n{AGAIN}", verdict, call=call, max_tokens=2600, avoid=avoid)
