"""Find out what the client needs: read what the world shows, ask its people, try the practice services.

The people answer what they are asked, so the questions decide what the product can know. Suggested questions are
asked first, without a model. After that a model looks for gaps, round by round, until it has none or the
questions are used up. Everything is logged with the reason for asking.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .approvals import CONFIRMED, drop_unfounded, hold, name_proof, note_units, paying, settle_limits, settle_routes
from .gateway import refusal_code, takes_key
from .mold import SHAPE, check_approvals, check_mold, check_order, preserve_transitions, speaks_of_approval
from .records import (PRICE_QUESTION, WHY_PRICE, WHY_RECORDS, add_readings, amounts_text, drop_harness_notes, ids_in, one_key_readers,
                      record_question)
from .routing import For, Router
from .store import RunStopped, Store, digest
from .world import CONTROL_ONCE, CONTROL_REPEATABLE, OperationLog, WorldClient, WorldError, WorldOutcomeUnknown, WorldUnavailable

log = logging.getLogger(__name__)
MAX_QUESTIONS = 60  # official limit per order
MAX_QUESTION = 500  # official limit in characters
CONTROL = CONTROL_ONCE | CONTROL_REPEATABLE
LAST_TRY = 3  # a model may correct its approval terms twice; what is open then is held for a person
NO_ANSWER = ("(no answer", "(refused")  # how a question without an answer is kept
WHY_DIRECT = "DIRECT: money and messages, asked of everybody"
DIRECT_MONEY = ("What are the rules for fees, deductions and caps on refunds and credits, and what is the maximum amount that a refund or credit may never exceed?",
                "What do you do when an item does not arrive, and what when it arrived spoiled or in bad condition: refund or credit, how much, and what proof is needed?")
DIRECT_WORDS = "What is the tone and required content for our customer messages, and is there a standard signature?"
LOST = "(no answer arrived; the question may have been counted)"
OPEN = re.compile(r"\bASK\b|NOBODY KNOWS|NOT SETTLED")  # how a topic is marked that nothing settles

INTERVIEW = """You prepare the specification of a small software product for a client. You talk to the client's people
and look at practice copies of the client's systems. Nobody else will ask anything after you, and the product is built only from
what you find out. People answer exactly what they are asked; vague questions get vague answers; some facts come out only if the
right person gets the right question.

Return only JSON:
{"topics": {"T1": "Q3, Q7 | document name | REQUEST | WORLD | SERVICES | PRACTICE COPY | ASK | NOBODY KNOWS", ...one entry for every topic below},
 "ask": [{"person": "id", "question": "one specific question, at most 300 characters", "why": "T5: what it decides"}],
 "look": [{"tool": "service tool", "arguments": {...}, "why": "..."}]}

A topic is settled when an answer or a document settles it completely for this client. Write ASK while anything about it is open,
and ask about it now. Otherwise name what settles it: the answers, the document or the part of the material. Write NOBODY KNOWS only after two different people were asked about it, or if it cannot apply here.

Rules for questions: one subject per question, in the plain words that this person would use in their job. Ask each person about
their own field first. If an answer does not fit or says that someone else knows, ask another person or use other words; never send
the same question twice in other words to the same person. An answer that is missing, refused or about something else settles nothing. Ask about concrete situations: "What do you do when ...?"
Use "look" on the practice systems to see real records, including tools that change something: it is a practice copy and is reset
afterwards. Copy ids from what you have seen; do not invent them. At most 10 questions and 8 looks per answer."""

TOPICS = {
    "T1": "how success is measured",
    "T2": "each rule of the normal case: exact numbers, units, and whether the limit itself counts",
    "T3": "fees, deductions, bonuses, caps, and what the result may never exceed",
    "T4": "what happens just outside each limit, and far outside it",
    "T5": "safety: somebody was hurt or is in danger; who handles it and what the product must not do then",
    "T6": "legal threats, disputes, fraud, people who come again and again",
    "T7": "which cases always go to a person, and exactly how they are handed over (tool, status, channel)",
    "T8": "approvals: from which amount, whether that amount itself needs one, where to ask, what the request must contain",
    "T9": "what happens after a rejected approval, and when nobody answers",
    "T10": "the person cannot be identified, or an id is missing, wrong, or fits several records: what to ask, which status",
    "T11": "records in an unusual state: not finished yet, already done, partly done, incomplete, damaged, bundled, a gift",
    "T12": "every status, flag and field seen in the records and tools: when it is set and what it changes",
    "T13": "the person wants something else than the rules allow: which alternatives are offered, and what if they decline",
    "T14": "wording: tone, what every message must name, signature, language",
    "T15": "every kind of event and scheduled job that the product receives, and what has to be done and sent for each",
    "T16": "service failures, duplicate events, and what must never happen twice",
    "T17": "which clock, time zone and first day count for dates",
    "T18": "exceptions for certain people, goods, seasons or dates; which rule wins when two apply",
    "T19": "what is noted internally, for whom, and what must never be shown to an outside person",
}

MOLD = """You write the mold: the exact specification that a product is built from and checked against. Use only the material
below. The people's answers and documents are the truth; do not add rules from your own knowledge of such businesses.
- One rule per statement that can be checked separately. Keep the client's own rule names if there are any.
- Preserve explicit required actions, state changes and their conditions as rules with their source references. An entry under
  "decisions", a service description, or an interview topic summary is not a rule the builder and examiner can enforce.
- Write amounts in the unit that the services use, and say so. State each limit exactly, including whether the limit itself counts.
- Where the material is silent but the product needs a decision, choose the careful option and mark it: source.type "default".
- "readings" are the facts that the product must take from a person's free text. Everything else comes from services and code. Give
  each one a closed question. The product never lets a text decide amounts or whether a rule applies. Include readings for
  everything on which a rule depends, such as what the person wants, and one for text that asks for something unsafe or unusual.
  An action that needs a fact from the person, such as a new address, a week or a meal, needs a "text" reading with the name of that argument.
- A rule that pays the price of one item says from which service and field that price comes, as seen on the practice copy. The total of an order
  is not the price of an item.
- The part WHERE AMOUNTS STAND is a note of the harness, not a word of the client. Never make a rule of it, never cite it and never name an answer as
  its source. The builder and the examiner get it anyway. If it says that no item price was seen, add an open point.
- If a service can refund or credit an order, include a "choice" reading for whether the person means the whole order or single items of it.
- "guards": one for every tool that a rule about approvals concerns, also when that rule is a default, with the ids of all rules about that
  approval. The limit is in the service's unit and is the number that a confirmed rule states; an amount above it needs approval. If
  nobody settled the amount, set limit to null: then every use waits for an approval. If no service can ask for the approval, set
  approval_tool and approval_amount_field to null: then a person takes the case. The rule about an approval also says where the client wants to
  be asked and who may approve, exactly as the client said it; approval_route repeats the place. The harness accepts no other place or person.
- Every tool that moves money needs a decision about approvals: a guard, or an entry in "no_approval" that names the confirmed rule which
  says that no approval is needed. If nobody said either, add a default rule that it waits for approval, and a guard with limit null. A rule with
  an approval limit states the action, the amount and its unit, such as "Refunds above 12000 cents need approval", and its source.ref names
  the answer or document that states this limit. If the tools do not say in which unit they count money, one confirmed rule must say it.
- A guard's "currency" is the currency of its limit. If a rule adds up several payments of one order, ticket or case before it compares them with the
  limit, set "per" to the id field of that record in the payment's arguments or in the event, or to "case".
- An exemption that hangs on a condition, such as "no approval if the customer is verified", is not free: keep the condition in the rule, write a guard
  with limit null, and put into "unless" the fact of a reading service that shows it. If no service shows it, leave "unless" out: then every use waits.
- "events": use the exact kinds. A decision on an approval arrives as kind "approval.decided" with payload
  {"approval_id", "subject", "amount", "decision": "approved" or "rejected", "by"}, possibly twice.
- "precedence": what the material says about which rule wins, with the reason.
- "order": all rule ids in one list. When two applicable rules conflict, the earlier one decides. Preserve independent steps. Go through the pairs that can
  meet in one case. Where nobody said which one decides, put the careful rule first (no payment, a person decides) and add the pair to
  "order_defaults" with the reason. Never hide such a choice.
Return only JSON in this shape:
""" + SHAPE

CHANGE = """A product is live and its client wants a change. Work out exactly what changes in its specification. Return only JSON.

If something that decides money, limits or who is affected is unclear, ask first, at most 4 short specific questions:
{"ask": [{"person": "id", "question": "...", "why": "..."}]}
Otherwise return only what is different from the specification that is live now:
{"summary": "the change in one sentence",
 "rules": [complete new versions of changed rules under their old ids, and new rules under new ids],
 "removed": ["ids of rules that no longer exist"],
 "precedence": null or the complete new list, "guards": null or the complete new list, "no_approval": null or the complete new list,
 "order": null or the complete new order of all rule ids (needed when a rule is new), "order_defaults": null or the complete new list,
 "older_cases": {"policy": "old" or "new", "rules": ["id of the confirmed rule that says so, needed for new"]},
 "readings": [new or changed readings], "services": [...], "events": [new or changed events]}
Every rule has "id", "kind" (decision, money, safety, communication or operation), "text" and "source"
{"type": "person, document, request or default", "ref": "Q1, a document name, or request", "reason": "..."}; the change itself is type "request".

- Keep everything that the client did not mention. Change every rule and every guard that the new numbers touch.
- A changed rule states from when it applies, and what still holds for cases that were opened or requested before. Say which field or time of the
  real records or events decides that. If nothing shows it, the moment at which the case arrives decides. If the client does not say
  what happens to older cases, they keep the old rule; mark that as "default".
- "older_cases" says which approval terms the harness enforces for cases that were opened before: "old" keeps the terms of their own version, "new" moves
  them to the new terms. "new" needs a rule from the client that names open, older or all cases.
- Never loosen safety rules or approval limits beyond the client's words."""

REVIEW = """Compare the specification with the material. List what the material says and the specification leaves out, changes,
or states less exactly: numbers, limits, exceptions, order of rules, wording, hand-over, events, tools. Look at every
answer and document one by one. Ignore style. Return only JSON: {"problems": ["..."]}. An empty list means that nothing is missing."""


@dataclass
class Findings:
    """What discovery knows. Kept as one JSON file per order."""

    view: Any = None
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    documents: dict[str, Any] = field(default_factory=dict)
    samples: list[dict[str, Any]] = field(default_factory=list)  # {tool, arguments, result | error}
    topics: dict[str, str] = field(default_factory=dict)  # where each topic was settled
    rounds: int = 0
    finished: bool = False  # the interview
    complete: bool = False  # the interview, the service answers and the reset of the practice copy


def people(view: Any) -> list[dict[str, Any]]:
    """The client's people. The live world calls them `personas`."""
    inner = view["data"] if isinstance(view, dict) and isinstance(view.get("data"), dict) else view
    found = inner.get("people") or inner.get("personas") if isinstance(inner, dict) else None
    return [p for p in found or [] if isinstance(p, dict) and p.get("id")]


def unanswered(row: dict[str, Any]) -> bool:
    return str(row["answer"]).startswith(NO_ANSWER)


def usable(rows: list[dict[str, Any]]) -> set[int]:
    """The numbers of the questions whose answers can settle something."""
    return {r["seq"] for r in rows if not unanswered(r)}


def reply_text(reply: Any) -> str | None:
    """What the person said, or None if the reply is empty, an error or without readable text. Such a reply is not an answer."""
    if isinstance(reply, str) and (not reply.strip() or reply.strip()[0] in "{["):  # data sent as text
        try:
            reply = json.loads(reply)
        except ValueError:
            return None
    if isinstance(reply, dict):
        inner, parts = reply, [reply]
        while isinstance(deeper := next((inner[k] for k in ("data", "response", "result") if isinstance(inner.get(k), dict)), None), dict) and len(parts) < 5:
            inner = deeper
            parts.append(inner)
        if any(map(_is_error, parts)):
            return None
        reply = next((inner[k] for k in ("answer", "text", "reply", "message") if inner.get(k) is not None), None)
        if isinstance(reply, str) and reply.strip()[:1] in ("{", "["):
            return None  # data instead of a person's words
    if not isinstance(reply, str) or not re.search(r"\w", reply) or reply.strip().lower() in ("null", "none", "undefined"):
        return None
    return None if SERVICE_ERROR.match(reply) else reply.strip()


# A service speaks here, not a person: "503 Service Unavailable", "Error: timed out", "persona_not_found".
SERVICE_ERROR = re.compile(
    r"""\W*(?:(?:internal\s+|server\s+|fatal\s+|unexpected\s+|unknown\s+|service\s+|tool\s+|api\s+)*(?:error|exception|failure)\s*(?:[:(\[#\d-]|\W*$)
    |error\s+(?:code|executing|calling|while|occurred|processing)\b|an?\s+(?:internal\s+|unexpected\s+|unknown\s+)?error\s+(?:has\s+)?occurred\b
    |traceback\b|(?:http(?:/\d\S*)?\s*(?:status\s*)?(?:code\s*)?:?\s*)[1345]\d\d\b
    |[45]\d\d\s*[:,-]?\s*(?:internal|bad|service|server|gateway|too\s+many|not\s+found|forbidden|unauthori[sz]ed|unavailable|timeout|error)|(?:429|50[234])\W*$
    |(?:the\s+)?(?:service|server|gateway|request|connection|upstream|tool|persona|api)\s+(?:is\s+|was\s+|has\s+)?(?:temporarily\s+|currently\s+)?
      (?:unavailable|timed?\s?out|timeout|failed|refused|reset|not\s+found|rejected)\b
    |(?:temporarily\s+)?unavailable\W*$|timed?\s?out\W*$|rate\s+limit(?:ed)?\b|too\s+many\s+requests\b|access\s+denied\W*$|bad\s+gateway\b|(?:[a-z]+_)*(?:not_found|not_allowed|error|timeout|timed_out|unavailable|denied|closed|invalid|failed|limited|forbidden|refused|exceeded)(?:_[a-z]+)*\W*$)""",
    re.I | re.X)
_ERROR_STATE = re.compile(r"error|fail|unavailable|time[d_ -]*out|refused|rejected|denied|not[_ ]found|invalid|^[45]\d\d$", re.I)


def _is_error(part: dict[str, Any]) -> bool:
    """Does the service say that something went wrong, in any of the ways in which services say it?"""
    if any(part.get(k) for k in ("error", "errors", "exception", "error_code", "error_message")) or any(
            part.get(k) is False for k in ("ok", "success")) or part.get("is_error") is True or part.get("isError") is True:
        return True
    states = [part.get(k) for k in ("status", "state", "type", "outcome")]
    code = part.get("code", part.get("status_code"))
    return any(isinstance(s, str) and _ERROR_STATE.search(s.strip()) for s in states) or any(
        type(n) is int and n >= 400 for n in (*states, code)) or isinstance(code, str) and bool(
        _ERROR_STATE.search(code) or code.strip() and "answer" not in part)


_SAYS = {"message", "msg", "detail", "details", "reason", "description", "status_text", "hint"}
_SHORT = {*_SAYS, "status", "state", "code", "type", "title", "outcome", "data", "result", "response", "body", "path", "instance", "retryable", "retry_after",
          "timestamp", "time", "service", "tool"}
_TRACE = re.compile(r"^(?:trace|span|request|correlation|session|log|error|incident|support|call|transaction_trace|debug)(?:_|$)|^x_", re.I)
_OWN = re.compile(r"(?:^|_)(?:id|number|no|ref|reference|key|email|name)$", re.I)
_BROKEN = re.compile(r"(?:\w+[_ -])?(?:error|exception|unavailable|time[d_ -]*out)", re.I)


def service_error(answer: Any) -> str | None:
    """The text of an error that came as a normal answer, such as {"error": "timeout"}. None for a real answer. A record may itself have the state
    "failed", with a reason. It is a record if it names itself, as with a refund_id; fields that only help to trace a call do not count."""
    if answer is None or isinstance(answer, str) and (not answer.strip() or SERVICE_ERROR.match(answer)):
        return str(answer or "empty answer")
    if isinstance(answer, list):
        found = [service_error(a) for a in answer if isinstance(a, dict)]
        return found[0] if found and len(found) == len(answer) and all(found) else None
    if not isinstance(answer, dict):
        return None
    part = {re.sub(r"(?<=[a-z])(?=[A-Z])|-", "_", str(k)).lower(): v for k, v in answer.items()}
    words = [str(part[k]).strip() for k in ("status", "state", "type", "code", "outcome") if isinstance(part.get(k), (str, int)) and not isinstance(part[k], bool)]
    facts = {k for k in part if not _TRACE.search(k)} - _SHORT
    says, named = any(part.get(k) for k in _SAYS), any(_OWN.search(k) and part[k] not in (None, "") for k in facts)
    if any(part.get(k) for k in ("error", "errors", "exception", "error_code", "error_message")) or any(part.get(k) is False for k in ("ok", "success")) or (
            part.get("is_error") is True) or any(re.fullmatch(r"[45]\d\d", str(part.get(k))) for k in ("http_status", "status_code", "http_code", "http_status_code")) or (
            any(map(_BROKEN.fullmatch, words)) and (says or not facts)) or any(map(_ERROR_STATE.search, words)) and not named and (says or not facts):
        return short(answer, 300)
    return next((found for k in ("data", "result", "response", "body") if isinstance(part.get(k), (dict, list, str)) and part[k] not in ("", [], {}) and (
        found := service_error(part[k]))), None)


_RESULT = re.compile(r"(?:^|_)(?:ok|success|succeeded|successful|status|state|code|outcome|result|reset|done|completed?|finished|applied|accepted|restored|cleared|ready)$", re.I)
_TROUBLE = re.compile(r"error|fail|exception|warning|problem|missing|remaining|pending|skipped|partial|denied|refused|rejected|abort|timed?_?out|retry_after|incomplete|unsuccess|stale", re.I)
_NOT_DONE = re.compile(r"error|fail|exception|unavailable|time[d_ -]*out|refused|reject|denied|not[_ ]|n't\b|cannot|unable|invalid|pending|queued|in[_ ]progress|running|partial|skipped|cancel|"
                       r"abort|incomplete|unsuccess|^(?:no|none|null|false|0|never)$|\b[45]\d\d\b", re.I)


_RESET_SUCCESS = re.compile(r"^(?:ok|success|succeeded|done|completed?|reset|ready|true)$", re.I)
_RESET_COUNT = re.compile(r"(?:^|_)(?:cleared|restored|applied|completed|finished|accepted)$", re.I)
_HTTP_STATUS_TEXT = re.compile(r"^(?:HTTP(?:/\d+(?:\.\d+)?)?\s+(?:status\s*)?(?:code\s*)?:?\s*)?([1-5]\d\d)\b(?!\.\d)", re.I)

_CARRIER = re.compile(r"^(?:data|result|response|body|payload|answer|output|value|reply|practice_reset)$", re.I)


def did_reset(answer: Any) -> bool:
    """Does nothing in this answer speak against the reset? Each field that tells how it went has to agree, at any depth: `"reset": true` next to
    `"result": false` proves nothing. Wording that says neither is accepted, because the official guide does not describe the answer."""
    if isinstance(answer, dict):
        fields = [(re.sub(r"(?<=[a-z])(?=[A-Z])|-", "_", str(name)).lower(), value) for name, value in answer.items()]
        success = any(_RESULT.search(key) and key.rsplit("_", 1)[-1] != "code" and not _TROUBLE.search(key)
                      and (value is True or isinstance(value, str) and _RESET_SUCCESS.fullmatch(value.strip()))
                      for key, value in fields)
        for key, value in fields:
            if _TROUBLE.search(key):
                if value not in (None, False, 0, "", [], {}) and not (isinstance(value, str) and re.fullmatch(r"(?:none|no|0|false|null)", value.strip(), re.I)):
                    return False
            elif _RESULT.search(key) and not isinstance(value, (dict, list)):
                # A zero diagnostic code needs independent confirmation in the same response object.
                if success and (key == "code" or key.endswith("_code")) and (type(value) in (int, float) and value == 0 or value == "0"):
                    continue
                if _RESET_COUNT.search(key) and type(value) is int and value >= 0:
                    continue
                if value is None:
                    if not re.search(r"result|code", key, re.I):
                        return False
                elif not did_reset(value):
                    return False
            elif _CARRIER.search(key) and value not in (None, "") and not did_reset(value):  # the answer itself in an envelope
                return False
            elif isinstance(value, (dict, list)) and not did_reset(value):
                return False
            elif isinstance(value, str) and re.search(r"message|detail|reason|note|text|description", key, re.I) and not did_reset(value):
                return False
        return service_error(answer) is None
    if isinstance(answer, list):
        return all(did_reset(v) for v in answer)
    if type(answer) in (int, float):  # 503 alone is an error, and 0 alone says nothing good
        return answer == 1 or 200 <= answer < 300
    if isinstance(answer, str):
        reply = answer.strip()
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", reply):
            return did_reset(float(reply))
        if (status := _HTTP_STATUS_TEXT.match(reply)) and not did_reset(int(status[1])):
            return False
        return not _NOT_DONE.search(re.sub(r"\b(?:no|0|without(?: any)?) (?:errors?|failures?|problems?)\b", "", reply, flags=re.I))
    return answer is not False


_PASSING = re.compile(r"unavailable|time[d_ -]*out|too[_ ]many|rate[_ ]limit|try[_ ]again|temporar|overload|internal|\b(?:429|50[0234])\b|retry", re.I)


NAMELESS = "it names no answer, no document and no part of the material"
_SAYS_NOTHING = re.compile(r"\bnot my (?:field|area|department|job)\b|\bI (?:do not|don't) know\b|\bno idea\b|\bask (?:a colleague|somebody else|someone else)\b", re.I)
MATERIAL = re.compile(r"\b(?:REQUEST|WORLD|SERVICES|PRACTICE COPY)\b")


def topic_problem(where: Any, rows: list[dict[str, Any]], documents: set[str]) -> str | None:
    """Why this does not settle a topic. None if it is settled, or openly left unsettled."""
    text = str(where)
    if OPEN.search(text):
        return None
    cited = {int(n) for n in re.findall(r"\bQ(\d+)\b", text)}
    if missing := cited - {r["seq"] for r in rows}:
        return f"there is no {', '.join(f'Q{n}' for n in sorted(missing))}"
    if silent := cited - {r["seq"] for r in rows if not unanswered(r) and not _SAYS_NOTHING.search(str(r["answer"]))}:
        return f"{', '.join(f'Q{n}' for n in sorted(silent))} got no answer that can be used"
    if not cited and not any(d and d in text for d in documents) and not MATERIAL.search(text):
        return NAMELESS
    return None


def unsettled(topics: dict[str, str]) -> list[str]:
    return [t for t, where in topics.items() if t in TOPICS and OPEN.search(str(where))]


def short(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " ...(cut)"


def describe_tools(tools: dict[str, dict[str, Any]], *, text: int = 260) -> str:
    lines = []
    for name, tool in tools.items():
        if name in CONTROL:
            continue
        schema = tool["input_schema"]
        required = set(schema.get("required") or [])
        arguments = ", ".join(
            f"{n}{'' if n in required else '?'}: " + ("|".join(map(str, p["enum"])) if "enum" in p else str(p.get("type") or p.get("anyOf") or "any"))
            for n, p in (schema.get("properties") or {}).items() if n != "idempotency_key")
        lines.append(f"- {name}({arguments}) [{'changes something' if takes_key(tool) else 'reads'}] {short(tool['description'], text)}")
    return "\n".join(lines)


def samples_text(samples: list[dict[str, Any]], *, per_tool: int = 1, limit: int = 900) -> str:
    """Real answers of the practice services: at most `per_tool` good ones and one refusal for each tool."""
    kept: dict[tuple[str, bool], int] = {}
    lines = []
    for sample in sorted(samples, key=lambda s: -len(json.dumps(s.get("result")))):
        if "result" in sample and (wrong := service_error(sample["result"])) is not None:
            sample = {"tool": sample["tool"], "arguments": sample["arguments"], "error": wrong}
        kind = (sample["tool"], "error" in sample)
        kept[kind] = kept.get(kind, 0) + 1
        if kept[kind] <= per_tool:
            answer = f"refused: {short(sample['error'], 200)}" if "error" in sample else short(sample["result"], limit)
            lines.append(f"{sample['tool']}({json.dumps(sample['arguments'])}) -> {answer}")
    return "\n".join(lines)


def outline(values: list[Any]) -> str:
    """The structure that real answers had in common: names and kinds, no values. `?` marks a field that some of them did not have."""
    parts: list[str] = []
    objects, lists = [v for v in values if isinstance(v, dict)], [v for v in values if isinstance(v, list)]
    if objects:
        ids = [k for v in objects for k in v]
        if ids and all(isinstance(x, dict) for v in objects for x in v.values()) and all(re.search(r"\d", k) for k in ids):
            parts.append(f"{{each id: {outline([x for v in objects for x in v.values()])}}}")  # records under their own ids
        else:
            names = dict.fromkeys(ids)
            parts.append("{" + ", ".join(f"{n}{'' if all(n in v for v in objects) else '?'}: {outline([v[n] for v in objects if n in v])}" for n in names) + "}")
    if lists:
        items = [x for v in lists for x in v]
        parts.append(f"[{outline(items)}, ...]" if items else "[] (entries never seen)")
    for value in values:
        kind = ("null" if value is None else "true/false" if isinstance(value, bool) else "whole number" if isinstance(value, int) else
                "number" if isinstance(value, float) else "text" if isinstance(value, str) else None)
        if kind and kind not in parts:
            parts.append(kind)
    return " or ".join(parts) or "nothing"


def declared(tool: dict[str, Any]) -> dict[str, Any] | None:
    """The service's own description of its answer, if it names any field."""
    schema = tool.get("output_schema")
    return schema if isinstance(schema, dict) and any(f'"{k}"' in json.dumps(schema) for k in ("properties", "additionalProperties", "items")) else None


def real_answers(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The samples that show what a service answers, without refusals and errors."""
    return [s for s in samples if "result" in s and service_error(s["result"]) is None]


def never_seen(tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]]) -> list[str]:
    """Services whose answer nobody knows: not described by the service and never received."""
    known = {s["tool"] for s in real_answers(samples)}
    return [n for n, t in tools.items() if n not in CONTROL and n not in known and not declared(t)]


def answers_text(tools: dict[str, dict[str, Any]], samples: list[dict[str, Any]]) -> str:
    """What each service answers, and how we know it. Where we do not know it, this says so instead of leaving a guess to the reader."""
    lines, unknown = [], set(never_seen(tools, samples))
    for name, tool in tools.items():
        if name in CONTROL:
            continue
        seen = [s["result"] for s in real_answers(samples) if s["tool"] == name]
        if schema := declared(tool):
            lines.append(f"- {name} -> declared by the service: {short(schema, 1500)}")
        if seen:
            lines.append(f"- {name} -> seen in {len(seen)} real answer{'s' if len(seen) > 1 else ''}: {short(outline(seen), 1200)}")
        if name in unknown:
            lines.append(f"- {name} -> NOT KNOWN: never received and not described")
    return "\n".join(lines)


def conversation_text(rows: list[dict[str, Any]]) -> str:
    return "\n".join(f"Q{r['seq']} to {r['person']}: {r['question']}\nA{r['seq']}: {r['answer']}" for r in rows)


def _entries(value: Any) -> list[Any]:
    """The plain values in an answer. An answer such as {"loans": []} has none."""
    if isinstance(value, (dict, list)):
        return [x for v in (value.values() if isinstance(value, dict) else value) for x in _entries(v)]
    return [] if value is None else [str(value)]


def known_arguments(tool: dict[str, Any], samples: list[dict[str, Any]], most: int = 3) -> list[dict[str, Any]]:
    """Argument sets for a reading service, made only of values that the client's services have already used under that name.
    `email` also fits a field `member_email`. All values of one set come from one place, because they belong together."""
    fields, needed = tool["input_schema"].get("properties") or {}, tool["input_schema"].get("required") or []
    kinds = {"string": str, "integer": int, "number": (int, float), "boolean": bool}

    def fits(name: str, value: Any) -> bool:
        wanted = kinds.get(fields.get(name, {}).get("type"))
        return not isinstance(value, (dict, list)) and value not in (None, "") and (wanted is None or isinstance(value, wanted)) and (
            not isinstance(value, bool) or wanted is bool) and value in fields.get(name, {}).get("enum", [value])

    def places(value: Any, around: dict[str, Any]):
        if isinstance(value, dict):
            here = around | {k: v for k, v in value.items() if not isinstance(v, (dict, list))}
            yield here
            for key, inner in value.items():
                if key.endswith("_ids") and isinstance(inner, list):  # {"order_ids": ["O-1"]} names order ids
                    yield from ({**around, key[:-1]: v} for v in inner if not isinstance(v, (dict, list)))
                yield from places(inner, here)
        elif isinstance(value, list):
            for inner in value:
                yield from places(inner, around)

    found: list[dict[str, Any]] = [] if needed else [{}]
    for sample in real_answers(samples) if needed else ():
        for place in places(sample["result"], dict(sample["arguments"])):
            chosen = {n: next((v for k, v in sorted(place.items(), key=lambda kv: kv[0] != n)
                               if (k == n or k.endswith(f"_{n}")) and fits(n, v)), None) for n in needed}
            if None not in chosen.values() and chosen not in found:
                found.append(chosen)
    return found[:most]


class Discovery:
    def __init__(self, store: Store, router: Router, client: WorldClient, order: dict[str, Any], call: For,
                 findings: Findings, save: Callable[[Findings], None], *, max_rounds: int = 8, reserve: int = 4):
        self.store, self.router, self.client, self.order, self.call = store, router, client, order, call
        self.findings, self._save, self.max_rounds, self.reserve = findings, save, max_rounds, reserve
        self._recovered = False

    # --- looking and asking ---------------------------------------------------------------------
    async def survey(self, *, ask: bool = True) -> None:
        """What needs no model: the brief, the tools, every document, and the questions the world suggests."""
        found = self.findings
        if found.view is None:
            found.view = await self._call("view")
            self._may_go_on()
            found.tools = await self.client.tools()
            self._save(found)
        for tool in [n for n, t in found.tools.items() if re.search(r"(^|_)list$", n) and n not in CONTROL and not takes_key(t)
                     and not t["input_schema"].get("required")]:
            listed = await self._look(tool, {})
            reader = tool.removesuffix("list") + "read"
            for name in _ids(listed) if reader in found.tools else []:
                field_name = next(iter(found.tools[reader]["input_schema"].get("required") or []), None)
                if field_name and f"{name}" not in found.documents:
                    content = await self._look(reader, {field_name: name})
                    if content is not None:
                        found.documents[str(name)] = content
        self._save(found)
        if ask:
            roster = people(found.view)
            families = sorted({name.split("_", 1)[0] for name in found.tools if "_" in name and name not in CONTROL})
            topics = ", ".join(families + (["packing report"] if any("packing_report" in n for n in found.tools) else []))
            proposed = [(p["id"], [str(q) for q in p.get("suggested_questions") or []]) for p in roster]
            await self._ask_all([(person, question, "suggested by the client's world" if questions else "initial coverage across the client's people")
                                 for person, questions in proposed for question in questions or [
                                     f"What rules and exceptions do you own for these services: {topics or 'the requested product'}?"]])

    def _may_go_on(self) -> None:
        if reason := self.store.stopped(self.order["run_id"]):
            raise RunStopped(f"run {self.order['run_id']} is stopped: {reason}")

    async def _call(self, tool: str, arguments: dict[str, Any] | None = None, **options) -> Any:
        """Every call of discovery goes through here, so the kill switch also holds when discovery goes on after a stop or a restart."""
        self._may_go_on()
        return await self.client.call(tool, arguments, **options) if arguments is not None or options else await self.client.call(tool)

    async def _ask_all(self, questions: list[tuple[str, str, str]]) -> None:
        """The people are asked side by side, each of them one question at a time."""
        async def one(person: str) -> None:
            for question, why in [(q, w) for p, q, w in questions if p == person]:
                rows = [row for row in self.store.conversation(self.order["order_id"]) if row["person"] == person]
                seen, stale, asked = set(), 0, set()
                for row in rows:
                    answer = " ".join(str(row["answer"]).casefold().split())
                    asked |= set(re.findall(r"\bT\d+\b", str(row["why"])))
                    if row["why"] in (WHY_RECORDS, WHY_PRICE, WHY_DIRECT):  # the harness's own questions close nobody's interview
                        seen.add(answer)
                        continue
                    repeated = unanswered(row) or answer in seen or bool(re.search(
                        r"\bsame (?:answer|response) as (?:before|previously)\b|\bnothing (?:new|to add)\b", answer))
                    stale = stale + 1 if repeated else 0
                    seen.add(answer)
                # People answer by subject: somebody who repeats an answer can still know another topic. Nobody is asked about the same topic again.
                if stale >= 2 and not set(re.findall(r"\bT\d+\b", why)) - asked:
                    continue
                await self._ask(person, question, why)

        # Everyone finishes first. A question that is cut off may have been counted, and its answer would be lost.
        done = await asyncio.gather(*(one(p) for p in dict.fromkeys(p for p, _, _ in questions)), return_exceptions=True)
        if failed := next((e for e in done if isinstance(e, BaseException)), None):
            raise failed

    async def _ask(self, person: str, question: str, why: str) -> None:
        """The question is counted on disk before it is sent. One that may have arrived is never sent again."""
        order_id, question = self.order["order_id"], " ".join(question.split())[:MAX_QUESTION]
        self._recover()
        if self.store.reserve_question(order_id, person, question, why, MAX_QUESTIONS - self.reserve) != "new":
            return
        try:
            reply = await self._call("ask_person", {"persona_id": person, "question": question})
        except WorldOutcomeUnknown:
            answer = LOST
        except (WorldUnavailable, RunStopped):  # for a question this means that it never left the harness
            self.store.release_question(order_id, person, question)
            raise
        except WorldError as error:
            answer = f"(refused: {error})"
        else:
            answer = self._written(reply)
        self.store.add_answer(self.order, person, question, answer, why)

    @staticmethod
    def _written(reply: Any) -> str:
        if (text := reply_text(reply)) is None:
            return f"(no answer: the reply was empty or unreadable: {short(reply, 200)})"
        return f"Answer: {text}" if text.startswith(NO_ANSWER) else text  # a person's own words never look like our mark

    def _recover(self) -> None:
        """Questions that were on their way when the harness stopped. Nothing is sent again: an answer that was already stored is
        used, every other one stays counted and is kept as unanswered."""
        if self._recovered:
            return
        self._recovered = True
        log_ = OperationLog(self.store, self.order["product_id"], self.order["order_id"])
        for row in self.store.unrecorded_questions(self.order["order_id"]):
            saved = log_.saved("ask_person", {"persona_id": row["person"], "question": row["question"]})
            self.store.add_answer(self.order, row["person"], row["question"], self._written(saved["value"]) if saved else LOST, row["why"])

    async def _look(self, tool: str, arguments: dict[str, Any], strict: bool = False) -> Any:
        """One call to the practice copy. Answers and refusals are both kept, because the product will meet both. With `strict`, a service that
        cannot be reached now stops the work, so that it is tried again later."""
        if tool not in self.findings.tools or tool in CONTROL:
            return None
        if any(s["tool"] == tool and s["arguments"] == arguments for s in self.findings.samples):
            return None
        key = f"practice-{digest([self.order['order_id'], tool, arguments])[:24]}" if takes_key(self.findings.tools[tool]) else None
        sample: dict[str, Any] = {"tool": tool, "arguments": arguments}
        try:
            sample["result"] = await self._call(tool, arguments, idempotency_key=key)
        except (WorldUnavailable, WorldOutcomeUnknown) as error:  # neither an answer nor a refusal
            log.warning("practice call %s gave no answer: %s", tool, error)
            if strict:
                raise
            return None
        except WorldError as error:
            sample["error"] = refusal_code(str(error)) + ": " + str(error)[:300]
        if "result" in sample and (wrong := service_error(sample["result"])) is not None:  # an error is no example of what the service answers
            if _PASSING.search(wrong):
                log.warning("practice call %s answered with a passing error: %s", tool, wrong)
                if strict:
                    raise WorldUnavailable(f"{tool}: {wrong}")
                return None
            sample = {"tool": tool, "arguments": arguments, "error": wrong}
        self.findings.samples.append(sample)
        return sample.get("result")

    def _texts(self, rows: list[dict[str, Any]]) -> dict[str, str]:
        """The client's own words, by the names that rules use for them."""
        return {"request": self.order["request_text"], **{n: short(t, 100_000) for n, t in self.findings.documents.items()},
                **{f"Q{r['seq']}": r["answer"] for r in rows if not unanswered(r)}}

    def material(self, *, samples: int = 1) -> str:
        view = dict(self.findings.view) if isinstance(self.findings.view, dict) else {"view": self.findings.view}
        return "\n\n".join([
            f"REQUEST from {self.order['client_name']}:\n{self.order['request_text']}",
            f"WORLD:\n{short(view, 8000)}",
            "DOCUMENTS:\n" + ("\n".join(f"[{n}] {short(t, 9000)}" for n, t in self.findings.documents.items()) or "none"),
            f"SERVICES (practice copy):\n{describe_tools(self.findings.tools)}",
            f"SEEN ON THE PRACTICE COPY:\n{samples_text(self.findings.samples, per_tool=samples) or 'nothing yet'}",
            f"WHERE AMOUNTS STAND IN THE REAL RECORDS (written by the harness, not by the client):\n{amounts_text(self.findings.samples, self.findings.tools)}",
            f"ANSWERS SO FAR:\n{conversation_text(self.store.conversation(self.order['order_id'])) or 'none'}"])

    async def interview(self, task: str = "") -> None:
        """Round by round. The model has to account for every topic, so it cannot stop early without saying why."""
        known = {p["id"] for p in people(self.findings.view)}
        topics = "\n".join(f"{name}: {text}" for name, text in TOPICS.items())
        families = sorted({name.split("_", 1)[0] for name in self.findings.tools if "_" in name and name not in CONTROL})
        topics += "\nCover the applicable tool families: " + ", ".join(families)
        if any("packing_report" in name for name in self.findings.tools):
            topics += ". Ask about the packing report trigger, cutoff, contents and duplicate handling."
        topics += "\nAsk only new questions. Use every person's remit. Ask each person about every topic that they own and name the topic (T1 to T19) in its why. After two replies without new evidence a person is asked only about topics that they were not asked about yet."

        def check(plan: Any) -> Any:
            if not isinstance(plan, dict) or not isinstance(plan.get("topics"), dict) or not all(
                isinstance(plan.get(key), list) for key in ("ask", "look")
            ):
                raise ValueError("the plan needs a topics object and ask and look lists")
            for entry, fields in (("ask", ("person", "question")), ("look", ("tool", "arguments"))):
                if any(not isinstance(item, dict) or any(key not in item for key in fields) for item in plan[entry]):
                    raise ValueError(f"{entry} entries need {', '.join(fields)}")
            if unknown := [q["person"] for q in plan["ask"] if q["person"] not in known]:
                raise ValueError(f"there is nobody called {unknown}; the people are {sorted(known)}")
            rows, documents = self.store.conversation(self.order["order_id"]), set(map(str, self.findings.documents))
            # Keep usable actions and citations. A missing citation stays open instead of making the model regenerate the whole plan.
            topics = {}
            for topic in TOPICS:
                where = plan["topics"].get(topic)
                problem = topic_problem(where, rows, documents) if isinstance(where, str) else "no citation was supplied"
                if not problem and where == "ASK" and not (plan["ask"] or plan["look"]):
                    problem = "the plan asks for evidence without a follow-up"
                topics[topic] = f"NOT SETTLED: {problem}" if problem else where
            return plan | {"topics": topics}

        self._recover()
        while not self.findings.finished:
            left = MAX_QUESTIONS - self.reserve - self.store.questions_used(self.order["order_id"])
            if self.findings.rounds >= self.max_rounds or left <= 0:
                break
            plan = await self.router.complete_json(
                "interview", f"{INTERVIEW}\n\nTOPICS\n{topics}\n\n{task}\n\n{self.material(samples=2)}\n\nQuestions left: {left}. "
                f"Round {self.findings.rounds + 1} of {self.max_rounds}.", check, call=self.call, max_tokens=6000)
            for item in plan["look"][:8]:
                await self._look(item["tool"], item["arguments"])
            await self._ask_all([(q["person"], str(q["question"]), str(q.get("why", ""))) for q in plan["ask"][:10]])
            self.findings.rounds += 1
            self.findings.topics = {t: str(plan["topics"][t]) for t in TOPICS}
            self.findings.finished = not plan["ask"] and not plan["look"]
            self._save(self.findings)
        self.findings.finished = True
        self._save(self.findings)

    async def find_records(self, limit: int = 12) -> list[str]:
        """Open real records before the interview, so that everybody who writes rules, code or checks knows their layout. The ids come from the
        client's own words and records; if those name none, the people are asked. Needs no model and changes nothing."""
        found, order_id = self.findings, self.order["order_id"]
        readers = one_key_readers(found.tools)
        if not readers:
            return []

        def unopened() -> list[str]:
            opened = {s["tool"] for s in real_answers(found.samples) if any(_entries(s["result"]))}
            return [n for n in readers if n not in opened]

        def words() -> list[Any]:
            view = found.view if isinstance(found.view, dict) else {}
            scenario = view.get("scenario") if isinstance(view.get("scenario"), dict) else {}
            return [self.order["request_text"], scenario.get("instruction_md"), view.get("evidence"), view.get("inbox"), *found.documents.values(),
                    *(r["answer"] for r in self.store.conversation(order_id) if not unanswered(r))]

        async def open_them() -> None:
            # First what a record names under the same field, then every id that somebody mentioned. A wrong guess is only "unknown".
            await self.complete_samples(limit, strict=False)  # after the interview the same look is strict
            calls = 0
            for tool in unopened():
                for value in ids_in(words()):
                    if calls >= 2 * limit or tool not in unopened():
                        break
                    calls += 1
                    await self._look(tool, {readers[tool]: value})
            await self.complete_samples(limit, strict=False)

        await open_them()
        team = [p["id"] for p in people(found.view)]
        if team and unopened():
            await self._ask_all([(p, record_question([readers[n] for n in unopened()]), WHY_RECORDS) for p in team])
            await open_them()
        if team and paying(found.tools) and "WAS NOT SEEN" in amounts_text(found.samples, found.tools):
            await self._ask_all([(p, PRICE_QUESTION, WHY_PRICE) for p in team])
            await open_them()
        self._save(found)
        return unopened()

    async def ask_directly(self) -> None:
        """What every client has to settle about money and messages. Everybody is asked, because nobody's remit is written down, and a question that was
        sent before a restart is not sent again."""
        tools, team = self.findings.tools, [p["id"] for p in people(self.findings.view)]
        wanted = [*(DIRECT_MONEY if paying(tools) else ()), *((DIRECT_WORDS,) if any(
            takes_key(t) and {"text", "message", "body"} & set(t["input_schema"].get("properties") or {}) for t in tools.values()) else ())]
        room = MAX_QUESTIONS - self.reserve - self.store.questions_used(self.order["order_id"])
        while wanted and len(wanted) * len(team) > room // 2:  # at least half of what is left belongs to the interview
            wanted.pop()
        await self._ask_all([(p, q, WHY_DIRECT) for q in wanted for p in team])

    async def complete_samples(self, limit: int = 12, *, strict: bool = True) -> list[str]:
        """Call each reading service of the practice copy that nobody has called with success yet, so that its real answer is known.
        Needs no model. The arguments are values that earlier real answers already contained; nothing is invented, and a service
        that changes something is never called. Returns the services whose answer is still unknown."""
        tools, calls = self.findings.tools, 0
        for _ in range(3):  # one answer can hold the value that another service needs
            before = len(never_seen(tools, self.findings.samples))
            for name in never_seen(tools, self.findings.samples):
                if takes_key(tools[name]) or tools[name].get("read_only") is False:
                    continue
                for arguments in known_arguments(tools[name], self.findings.samples):
                    if calls >= limit:
                        break
                    if any(s["tool"] == name and s["arguments"] == arguments for s in self.findings.samples):
                        continue
                    calls += 1
                    try:
                        found = await self._look(name, arguments, strict=strict)
                    except (WorldUnavailable, WorldOutcomeUnknown, RunStopped):
                        self._save(self.findings)  # what was found is kept; discovery is not complete and goes on here
                        raise
                    except WorldError as error:
                        log.warning("practice call %s was not possible: %s", name, error)
                        break
                    if any(_entries(found)):
                        break  # a real record. Otherwise try another known value: an empty list shows little
            if len(never_seen(tools, self.findings.samples)) in (0, before):
                break
        self._save(self.findings)
        return never_seen(tools, self.findings.samples)

    async def reset_practice(self) -> None:
        if "practice_reset" in self.findings.tools:
            answer = await self._call("practice_reset")
            if answer not in (None, "") and not did_reset(answer):
                raise WorldUnavailable(f"practice_reset: {short(answer, 300)}")

    # --- the mold -------------------------------------------------------------------------------------
    async def make_mold(self, version: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        self._recover()
        answers = usable(rows := self.store.conversation(self.order["order_id"]))
        material = self.material()
        # After an interview every topic is accounted for. One that the questions never reached is open too.
        topics = unsettled({t: "NOT SETTLED" for t in TOPICS if self.findings.finished} | self.findings.topics)
        told = [self.order["request_text"], *map(str, self.findings.documents.values()), *(r["answer"] for r in rows if r["seq"] in answers)]
        approvals = any("approv" in n.lower() for n in self.findings.tools) or any(map(speaks_of_approval, told))
        if topics:
            material += ("\n\nNOT SETTLED WHEN THE QUESTIONS ENDED (decide from the last answers; where they are silent, take the careful option "
                         "and mark it \"default\")\n" + "\n".join(f"- {TOPICS[t]}" for t in topics))

        texts, gave, tried = self._texts(rows), {f"Q{r['seq']}": r["person"] for r in rows}, 0

        def check(value: Any) -> dict[str, Any]:
            nonlocal tried
            tried += 1
            if _readable(value):
                team = people(self.findings.view)
                value = add_readings(drop_harness_notes(value, texts), self.findings.tools)
                value = drop_unfounded(name_proof(value, self.findings.tools, texts), self.findings.tools)
                value = settle_routes(settle_limits(value, self.findings.tools, texts, gave, team), self.findings.tools, team, texts, gave)
                if tried >= LAST_TRY:  # what the model could not settle is held, not guessed
                    value = hold(value, self.findings.tools, texts)
            found = check_mold(value, self.findings.tools, answers, set(self.findings.documents), texts=texts)
            if "T8" in topics and approvals and not found["guards"] and (pay := paying(self.findings.tools)):
                raise ValueError("the material speaks of approvals, but nobody settled from which amount one is needed. Add a default rule that "
                                 f"every payment waits for an approval, and a guard with limit null for each of these tools: {pay}")
            found = preserve_transitions(found, self.findings.tools, texts, set(self.findings.documents))
            return note_units(found, self.findings.tools, texts)

        mold = await self.router.complete_json("mold", f"{MOLD}\n\nMATERIAL\n\n{material}", check,
                                               call=self.call, max_tokens=24_000)
        review = await self.router.complete_json(
            "interview", f"{REVIEW}\n\nMATERIAL\n\n{material}\n\nSPECIFICATION\n\n{json.dumps(mold)}",
            lambda value: [str(p) for p in value["problems"]], call=self.call, max_tokens=4000)
        if review:
            log.info("the review of the mold found %d points", len(review))
            tried = 0
            mold = await self.router.complete_json(
                "mold", f"{MOLD}\n\nMATERIAL\n\n{material}\n\nYOUR FIRST VERSION\n\n{json.dumps(mold)}\n\nA REVIEWER SAYS\n- "
                + "\n- ".join(review) + "\n\nCheck each point against the material, correct what is right about it, and send the complete mold.",
                check, call=self.call, max_tokens=24_000)
        return {"format": 1, "version": version, "client": self.order["client_name"], "order_id": self.order["order_id"],
                "run_id": self.order["run_id"], **mold, "review": review, "unsettled_topics": [TOPICS[t] for t in topics],
                "open_points": [*(mold.get("open_points") or []), *(f"Not settled in the interviews: {TOPICS[t]}" for t in topics)],
                "history": [{"version": version, "order_id": self.order["order_id"], "change": "First version"}]}


    async def change_mold(self, old: dict[str, Any], version: str) -> dict[str, Any]:
        """The mold of a live product with one change applied. The model states only what is different."""
        order_id, tools = self.order["order_id"], self.findings.tools
        known = {p["id"] for p in people(self.findings.view)}
        base = {k: old.get(k) for k in ("purpose", "rules", "precedence", "order", "order_defaults", "readings", "events", "services", "guards",
                                           "no_approval", "open_points")}
        documents = "\n".join(f"[{n}] {short(t, 4000)}" for n, t in self.findings.documents.items()) or "none"
        still_open = "\n".join(f"- {t}" for t in old.get("unsettled_topics") or []) or "none"
        self._recover()
        tried = 0

        def apply(value: Any) -> dict[str, Any]:
            if asked := value.get("ask"):
                if wrong := [q["person"] for q in asked if q["person"] not in known]:
                    raise ValueError(f"there is nobody called {wrong}; the people are {sorted(known)}")
                return {"ask": [(str(q["person"]), str(q["question"]), str(q.get("why", ""))) for q in asked[:4]]}
            removed = {str(r) for r in value.get("removed") or []}
            rules = {r["id"]: r for r in value.get("rules") or []}
            if not rules and not removed:
                raise ValueError("a change must change, add or remove at least one rule")
            if unknown := removed - {r["id"] for r in base["rules"]}:
                raise ValueError(f"removed names rules that do not exist: {sorted(unknown)}")
            new = {k: value[k] if value.get(k) is not None else base[k] for k in ("precedence", "guards", "no_approval", "order", "order_defaults")}
            if value.get("order") is None:
                new["order"] = [r for r in base["order"] or [] if r not in removed]
                new["order_defaults"] = [d for d in new["order_defaults"] or [] if not {d["first"], d["then"]} & removed]
            for name, key in (("readings", "name"), ("services", "tool"), ("events", "kind")):
                new[name] = list(({x.get(key): x for x in base[name]} | {x.get(key): x for x in value.get(name) or []}).values())
            # Rules that stay keep their old sources, whose Q numbers belong to the first conversation. Only new ones are checked.
            check_mold({"purpose": base["purpose"], **new, "rules": list(rules.values()) or base["rules"][:1]} if rules else
                       {"purpose": base["purpose"], **new, "rules": [base["rules"][0] | {"source": {
                           "type": "default", "ref": "", "reason": "unchanged"}}]},
                       tools, usable(self.store.conversation(order_id)), set(self.findings.documents), whole=False)
            kept = [rules.pop(r["id"], r) for r in base["rules"] if r["id"] not in removed]
            changed = [str(r["id"]) for r in value.get("rules") or []]
            complete = new | {"rules": kept + list(rules.values())}
            nonlocal tried
            tried += 1
            proof = self._texts(self.store.conversation(order_id)), set(changed)  # the other rules were proven by the first conversation
            complete = settle_routes(name_proof(complete, tools, *proof), tools, people(self.findings.view), proof[0],
                                     {f"Q{r['seq']}": r["person"] for r in self.store.conversation(order_id)}, old["guards"])
            new["guards"] = complete["guards"]
            before = " ".join(str(v) for g in old["guards"] for v in (g.get("approval_route") or {}).values())  # proven by the first conversation too
            proof = (proof[0] | {"the policy before": before} if before else proof[0]), proof[1]
            if tried >= LAST_TRY:
                complete = hold(complete | {"open_points": base["open_points"]}, tools, *proof)
                new |= {k: complete[k] for k in ("guards", "no_approval", "open_points") if k in complete}
            if wrong := check_order(complete) or check_approvals(complete, tools, *proof):
                raise ValueError("; ".join(wrong))
            fresh = self._texts(self.store.conversation(order_id))
            fresh = {ref: text for ref, text in fresh.items() if ref not in self.findings.documents}
            complete = preserve_transitions(complete, tools, fresh, set())
            older = older_terms(old, value.get("older_cases"), {str(r["id"]): r for r in complete["rules"]})
            changed += [r for r in complete["order"] if r not in new["order"]]
            return note_units(old | new | older | {"rules": complete["rules"], "order": complete["order"], "changed_rules": changed, "removed_rules": sorted(removed),
                                                   "change": " ".join(str(value["summary"]).split())[:300]}, tools, proof[0])

        for last in (False, True):
            tried = 0
            answers = conversation_text(self.store.conversation(order_id)) or "none"
            found = await self.router.complete_json(
                "mold", f"{CHANGE}\n\nTHE CHANGE, from {self.order['client_name']}, received at {self.order['virtual_now']}\n"
                f"{self.order['request_text']}\n\nANSWERS ABOUT THE CHANGE\n{answers}\n\nPEOPLE\n{json.dumps(people(self.findings.view))}"
                f"\n\nDOCUMENTS\n{documents}\n\nSERVICES\n{describe_tools(tools)}\n\nNEVER SETTLED BY THE CLIENT (do not treat as confirmed)\n{still_open}\n\nTHE SPECIFICATION THAT IS LIVE NOW\n{json.dumps(base)}"
                + ("\n\nNo more questions are possible. Choose the careful option for open points and mark it \"default\"." if last else ""),
                (lambda v: apply({**v, "ask": None})) if last else apply, call=self.call, max_tokens=12_000)
            if "ask" not in found:
                break
            await self._ask_all(found["ask"])
        return found | {"version": version, "order_id": order_id, "run_id": self.order["run_id"], "history": [
            *old.get("history", []), {"version": version, "order_id": order_id, "change": found["change"]}]}


def older_terms(old: dict[str, Any], wanted: Any, rules: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The approval terms of cases that are already open. They keep their own unless a confirmed rule moves them."""
    wanted = wanted if isinstance(wanted, dict) else {}
    if wanted.get("policy") == "new":
        named = [rules[r] for r in map(str, wanted.get("rules") or []) if r in rules]
        if not any(r["source"].get("type") in CONFIRMED and re.search(r"\b(?:open|older?|existing|earlier|already|pending|every|all|before)\b", str(r["text"]), re.I) for r in named):
            raise ValueError('older_cases "new" needs the id of a confirmed rule that says that open, older or all cases follow the new terms; otherwise it is "old"')
        return {"keeps_terms_of": []}
    return {"keeps_terms_of": sorted({*(old.get("keeps_terms_of") or []), str(old.get("version"))})}


def _readable(mold: Any) -> bool:
    """Can its rules and guards be looked at? If not, check_mold says why."""
    return isinstance(mold, dict) and all(isinstance(mold.get(k), list) and all(isinstance(x, dict) for x in mold[k]) for k in ("rules", "guards")) and all(
        isinstance(r.get("source"), dict) for r in mold["rules"])


def _ids(listed: Any) -> list[Any]:
    """The ids in the answer of a list tool, whatever the list is called."""
    if isinstance(listed, dict):
        listed = next((v for v in listed.values() if isinstance(v, list)), [])
    found = []
    for item in listed if isinstance(listed, list) else []:
        if isinstance(item, dict):
            item = next((item[k] for k in ("id", "page_id", "policy_id", "slug", "name", "title") if k in item), None)
        if item is not None:
            found.append(item)
    return found
