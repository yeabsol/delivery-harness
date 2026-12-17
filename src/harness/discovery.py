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

from .gateway import refusal_code, takes_key
from .mold import SHAPE, check_mold, check_order
from .routing import For, Router
from .store import Store, digest
from .world import CONTROL_ONCE, CONTROL_REPEATABLE, WorldClient, WorldError, WorldOutcomeUnknown, WorldUnavailable

log = logging.getLogger(__name__)
MAX_QUESTIONS = 60  # official limit per order
MAX_QUESTION = 500  # official limit in characters
CONTROL = CONTROL_ONCE | CONTROL_REPEATABLE
NO_ANSWER = ("(no answer", "(refused")  # how a question without an answer is kept

INTERVIEW = """You prepare the specification of a small software product for a client. You talk to the client's people
and look at practice copies of the client's systems. Nobody else will ask anything after you, and the product is built only from
what you find out. People answer exactly what they are asked; vague questions get vague answers; some facts come out only if the
right person gets the right question.

Return only JSON:
{"topics": {"T1": "Q3 | document name | ASK | NOBODY KNOWS", ...one entry for every topic below},
 "ask": [{"person": "id", "question": "one specific question, at most 300 characters", "why": "T5: what it decides"}],
 "look": [{"tool": "service tool", "arguments": {...}, "why": "..."}]}

A topic is settled when an answer or a document settles it completely for this client. Write ASK while anything about it is open,
and ask about it now. Write NOBODY KNOWS only after two different people were asked about it, or if it cannot apply here.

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
- Write amounts in the unit that the services use, and say so. State each limit exactly, including whether the limit itself counts.
- Where the material is silent but the product needs a decision, choose the careful option and mark it: source.type "default".
- "readings" are the facts that the product must take from a person's free text. Everything else comes from services and code. Give
  each one a closed question. The product never lets a text decide amounts or whether a rule applies. Include readings for
  everything on which a rule depends, such as what the person wants, and one for text that asks for something unsafe or unusual.
- "guards" list every tool that moves money when an approval limit applies to it, with the limit in the service's unit. An amount
  above the limit needs approval. Leave the list empty if the client has no such limit.
- "events": use the exact kinds. A decision on an approval arrives as kind "approval.decided" with payload
  {"approval_id", "subject", "amount", "decision": "approved" or "rejected", "by"}, possibly twice.
- "precedence": what the material says about which rule wins, with the reason.
- "order": all rule ids in one list. When two rules apply to the same case, the earlier one decides. Go through the pairs that can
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
 "precedence": null or the complete new list, "guards": null or the complete new list,
 "order": null or the complete new order of all rule ids (needed when a rule is new), "order_defaults": null or the complete new list,
 "readings": [new or changed readings], "services": [...], "events": [new or changed events]}
Every rule has "id", "kind" (decision, money, safety, communication or operation), "text" and "source"
{"type": "person, document, request or default", "ref": "Q1, a document name, or request", "reason": "..."}; the change itself is type "request".

- Keep everything that the client did not mention. Change every rule and every guard that the new numbers touch.
- A changed rule states from when it applies, and what still holds for cases that were opened or requested before. Say which field or time of the
  real records or events decides that. If nothing shows it, the moment at which the case arrives decides. If the client does not say
  what happens to older cases, they keep the old rule; mark that as "default".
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
    finished: bool = False


def people(view: Any) -> list[dict[str, Any]]:
    """The client's people. The live world calls them `personas`."""
    inner = view["data"] if isinstance(view, dict) and isinstance(view.get("data"), dict) else view
    found = inner.get("people") or inner.get("personas") if isinstance(inner, dict) else None
    return [p for p in found or [] if isinstance(p, dict) and p.get("id")]


def unanswered(row: dict[str, Any]) -> bool:
    return str(row["answer"]).startswith(NO_ANSWER)


def unsettled(topics: dict[str, str]) -> list[str]:
    return [t for t, where in topics.items() if t in TOPICS and re.search(r"\bASK\b|NOBODY KNOWS", str(where))]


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
        kind = (sample["tool"], "error" in sample)
        kept[kind] = kept.get(kind, 0) + 1
        if kept[kind] <= per_tool:
            answer = f"refused: {short(sample['error'], 200)}" if "error" in sample else short(sample["result"], limit)
            lines.append(f"{sample['tool']}({json.dumps(sample['arguments'])}) -> {answer}")
    return "\n".join(lines)


def conversation_text(rows: list[dict[str, Any]]) -> str:
    return "\n".join(f"Q{r['seq']} to {r['person']}: {r['question']}\nA{r['seq']}: {r['answer']}" for r in rows)


class Discovery:
    def __init__(self, store: Store, router: Router, client: WorldClient, order: dict[str, Any], call: For,
                 findings: Findings, save: Callable[[Findings], None], *, max_rounds: int = 8, reserve: int = 4):
        self.store, self.router, self.client, self.order, self.call = store, router, client, order, call
        self.findings, self._save, self.max_rounds, self.reserve = findings, save, max_rounds, reserve
        self._open = 0  # questions that are on their way

    # --- looking and asking ---------------------------------------------------------------------
    async def survey(self, *, ask: bool = True) -> None:
        """What needs no model: the brief, the tools, every document, and the questions the world suggests."""
        found = self.findings
        if found.view is None:
            found.view = await self.client.call("view")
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
            await self._ask_all([(p["id"], str(question), "suggested by the client's world")
                                 for p in people(found.view) for question in p.get("suggested_questions") or []])

    async def _ask_all(self, questions: list[tuple[str, str, str]]) -> None:
        """The people are asked side by side, each of them one question at a time."""
        async def one(person: str) -> None:
            for question, why in [(q, w) for p, q, w in questions if p == person]:
                await self._ask(person, question, why)

        # Everyone finishes first. A question that is cut off may have been counted, and its answer would be lost.
        done = await asyncio.gather(*(one(p) for p in dict.fromkeys(p for p, _, _ in questions)), return_exceptions=True)
        if failed := next((e for e in done if isinstance(e, BaseException)), None):
            raise failed

    async def _ask(self, person: str, question: str, why: str) -> None:
        known = self.store.conversation(self.order["order_id"])
        question = " ".join(question.split())[:MAX_QUESTION]
        if len(known) + self._open >= MAX_QUESTIONS - self.reserve or any(
                r["person"] == person and r["question"].lower() == question.lower() for r in known):
            return
        self._open += 1
        try:
            answer = await self.client.call("ask_person", {"persona_id": person, "question": question})
        except WorldOutcomeUnknown:
            answer = "(no answer arrived; the question may have been counted)"
        except WorldUnavailable:
            raise
        except WorldError as error:
            answer = f"(refused: {error})"
        finally:
            self._open -= 1  # nothing waits between here and the record below
        if isinstance(answer, dict):
            answer = answer["data"] if isinstance(answer.get("data"), dict) else answer
            answer = answer.get("answer") or answer.get("text") or json.dumps(answer, ensure_ascii=False)
        self.store.add_answer(self.order, person, question, str(answer), why)

    async def _look(self, tool: str, arguments: dict[str, Any]) -> Any:
        """One call to the practice copy. Answers and refusals are both kept, because the product will meet both."""
        if tool not in self.findings.tools or tool in CONTROL:
            return None
        if any(s["tool"] == tool and s["arguments"] == arguments for s in self.findings.samples):
            return None
        key = f"practice-{digest([self.order['order_id'], tool, arguments])[:24]}" if takes_key(self.findings.tools[tool]) else None
        sample: dict[str, Any] = {"tool": tool, "arguments": arguments}
        try:
            sample["result"] = await self.client.call(tool, arguments, idempotency_key=key)
        except WorldUnavailable as error:
            log.warning("practice call %s gave no answer: %s", tool, error)
            return None
        except WorldError as error:
            sample["error"] = refusal_code(str(error)) + ": " + str(error)[:300]
        self.findings.samples.append(sample)
        return sample.get("result")

    def material(self, *, samples: int = 1) -> str:
        view = dict(self.findings.view) if isinstance(self.findings.view, dict) else {"view": self.findings.view}
        return "\n\n".join([
            f"REQUEST from {self.order['client_name']}:\n{self.order['request_text']}",
            f"WORLD:\n{short(view, 8000)}",
            "DOCUMENTS:\n" + ("\n".join(f"[{n}] {short(t, 9000)}" for n, t in self.findings.documents.items()) or "none"),
            f"SERVICES (practice copy):\n{describe_tools(self.findings.tools)}",
            f"SEEN ON THE PRACTICE COPY:\n{samples_text(self.findings.samples, per_tool=samples) or 'nothing yet'}",
            f"ANSWERS SO FAR:\n{conversation_text(self.store.conversation(self.order['order_id'])) or 'none'}"])

    async def interview(self, task: str = "") -> None:
        """Round by round. The model has to account for every topic, so it cannot stop early without saying why."""
        known = {p["id"] for p in people(self.findings.view)}
        topics = "\n".join(f"{name}: {text}" for name, text in TOPICS.items())

        def check(plan: Any) -> Any:
            unknown = [q["person"] for q in plan["ask"] if q["person"] not in known]
            if unknown:
                raise ValueError(f"there is nobody called {unknown}; the people are {sorted(known)}")
            if missing := set(TOPICS) - set(plan["topics"]):
                raise ValueError(f"topics {sorted(missing)} are missing")
            silent = {f"Q{r['seq']}" for r in self.store.conversation(self.order["order_id"]) if unanswered(r)}
            if empty := [t for t in TOPICS if (named := set(re.findall(r"\bQ\d+\b", str(plan["topics"][t])))) and named <= silent]:
                raise ValueError(f"topics {empty} rest only on questions that got no answer: ask somebody else or in other words")
            open_topics = [t for t in TOPICS if "ASK" in str(plan["topics"][t])]
            if open_topics and not plan["ask"] and not plan["look"]:
                raise ValueError(f"topics {open_topics} are open, so ask about them")
            [(q["question"], x) for q in plan["ask"] for x in [q["person"]]], [(x["tool"], x["arguments"]) for x in plan["look"]]
            return plan

        while not self.findings.finished:
            left = MAX_QUESTIONS - self.reserve - len(self.store.conversation(self.order["order_id"]))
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

    async def reset_practice(self) -> None:
        if "practice_reset" in self.findings.tools:
            await self.client.call("practice_reset")

    # --- the mold -------------------------------------------------------------------------------------
    async def make_mold(self, version: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        answers = len(self.store.conversation(self.order["order_id"]))
        material = self.material()
        if topics := unsettled(self.findings.topics):
            material += ("\n\nNOT SETTLED WHEN THE QUESTIONS ENDED (decide from the last answers; where they are silent, take the careful option "
                         "and mark it \"default\")\n" + "\n".join(f"- {TOPICS[t]}" for t in topics))

        def check(value: Any) -> dict[str, Any]:
            return check_mold(value, self.findings.tools, answers, set(self.findings.documents))

        mold = await self.router.complete_json("mold", f"{MOLD}\n\nMATERIAL\n\n{material}", check,
                                               call=self.call, max_tokens=24_000)
        review = await self.router.complete_json(
            "interview", f"{REVIEW}\n\nMATERIAL\n\n{material}\n\nSPECIFICATION\n\n{json.dumps(mold)}",
            lambda value: [str(p) for p in value["problems"]], call=self.call, max_tokens=4000)
        if review:
            log.info("the review of the mold found %d points", len(review))
            mold = await self.router.complete_json(
                "mold", f"{MOLD}\n\nMATERIAL\n\n{material}\n\nYOUR FIRST VERSION\n\n{json.dumps(mold)}\n\nA REVIEWER SAYS\n- "
                + "\n- ".join(review) + "\n\nCheck each point against the material, correct what is right about it, and send the complete mold.",
                check, call=self.call, max_tokens=24_000)
        return {"format": 1, "version": version, "client": self.order["client_name"], "order_id": self.order["order_id"],
                "run_id": self.order["run_id"], **mold, "review": review, "unsettled_topics": [TOPICS[t] for t in topics],
                "history": [{"version": version, "order_id": self.order["order_id"], "change": "First version"}]}


    async def change_mold(self, old: dict[str, Any], version: str) -> dict[str, Any]:
        """The mold of a live product with one change applied. The model states only what is different."""
        order_id, tools = self.order["order_id"], self.findings.tools
        known = {p["id"] for p in people(self.findings.view)}
        base = {k: old.get(k) for k in ("purpose", "rules", "precedence", "order", "order_defaults", "readings", "events", "services", "guards")}
        documents = "\n".join(f"[{n}] {short(t, 4000)}" for n, t in self.findings.documents.items()) or "none"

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
            new = {k: value[k] if value.get(k) is not None else base[k] for k in ("precedence", "guards", "order", "order_defaults")}
            if value.get("order") is None:
                new["order"] = [r for r in base["order"] or [] if r not in removed]
                new["order_defaults"] = [d for d in new["order_defaults"] or [] if not {d["first"], d["then"]} & removed]
            for name, key in (("readings", "name"), ("services", "tool"), ("events", "kind")):
                new[name] = list(({x.get(key): x for x in base[name]} | {x.get(key): x for x in value.get(name) or []}).values())
            # Rules that stay keep their old sources, whose Q numbers belong to the first conversation. Only new ones are checked.
            check_mold({"purpose": base["purpose"], **new, "rules": list(rules.values()) or base["rules"][:1]} if rules else
                       {"purpose": base["purpose"], **new, "rules": [base["rules"][0] | {"source": {
                           "type": "default", "ref": "", "reason": "unchanged"}}]},
                       tools, len(self.store.conversation(order_id)), set(self.findings.documents), whole=False)
            kept = [rules.pop(r["id"], r) for r in base["rules"] if r["id"] not in removed]
            changed = [str(r["id"]) for r in value.get("rules") or []]
            if wrong := check_order(new | {"rules": kept + list(rules.values())}):
                raise ValueError("; ".join(wrong))
            return old | new | {"rules": kept + list(rules.values()), "changed_rules": changed, "removed_rules": sorted(removed),
                                "change": " ".join(str(value["summary"]).split())[:300]}

        for last in (False, True):
            answers = conversation_text(self.store.conversation(order_id)) or "none"
            found = await self.router.complete_json(
                "mold", f"{CHANGE}\n\nTHE CHANGE, from {self.order['client_name']}, received at {self.order['virtual_now']}\n"
                f"{self.order['request_text']}\n\nANSWERS ABOUT THE CHANGE\n{answers}\n\nPEOPLE\n{json.dumps(people(self.findings.view))}"
                f"\n\nDOCUMENTS\n{documents}\n\nSERVICES\n{describe_tools(tools)}\n\nTHE SPECIFICATION THAT IS LIVE NOW\n{json.dumps(base)}"
                + ("\n\nNo more questions are possible. Choose the careful option for open points and mark it \"default\"." if last else ""),
                (lambda v: apply({**v, "ask": None})) if last else apply, call=self.call, max_tokens=12_000)
            if "ask" not in found:
                break
            await self._ask_all(found["ask"])
        return found | {"version": version, "order_id": order_id, "run_id": self.order["run_id"], "history": [
            *old.get("history", []), {"version": version, "order_id": order_id, "change": found["change"]}]}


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
