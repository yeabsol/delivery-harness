"""Run 2 of 19 December: a note of the harness became a rule of the client, two rules had no valid check, a correction moved a check to the other
side of the limit, and people were left before anybody had asked them about their topic."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from harness.checks import impossible, missing_required_states
from harness.discovery import DIRECT_MONEY, DIRECT_WORDS, MOLD as MOLD_PROMPT, WHY_DIRECT
from harness.examiner import TRIES, Examiner
from harness.models import ModelError
from harness.records import amounts_text, drop_harness_notes
from harness.routing import For
from harness.templates import drift, state_calls, tidy, uncovered
from test_shared_improvements import Talk, desk

TEXT = {"type": "string"}


def tool(*needed, key=True, **more):
    return {"description": "", "input_schema": {"type": "object", "required": [*needed, *more, *(["idempotency_key"] if key else [])], "properties": {
        **{n: TEXT for n in needed}, **more, **({"idempotency_key": TEXT} if key else {})}}}


STATUS = tool("ticket_id", status={"type": "string", "enum": ["open", "pending", "closed"]})


# --- 1. a note of the harness is no rule of the client -------------------------------------------------------------------------
NOTE = {"id": "R4", "kind": "money", "text": "The price of one item was not seen in any real record. If a rule requires the price of an individual item to refund "
        "or credit, move no money and pass the case to a person.", "source": {"type": "person", "ref": "Q9", "reason": "WHERE AMOUNTS STAND dictates it."}}
LIMIT = {"id": "R3", "kind": "money", "text": "Refunds of €300.00 or more need Aoife's approval.", "source": {"type": "person", "ref": "Q6", "reason": "said"}}
SAID = {"Q9": "We want every customer sorted the same day. Ask me about anything specific.", "Q6": "Refunds of €300.00 or more need my approval.",
        "Q1": "Missing items are refunded to the card at the meal's price. Spoiled items get store credit, only with a photo."}


def test_the_rule_that_run_2_made_of_our_note_is_gone_everywhere():
    mold = {"rules": [LIMIT, NOTE], "order": ["R4", "R3"], "guards": [{"tool": "pay", "rules": ["R3", "R4"]}], "no_approval": [],
            "precedence": ["R4 before R3, to be careful", "R30 is something else"], "order_defaults": [{"pair": ["R4", "R3"]}]}
    found = drop_harness_notes(mold, SAID)
    assert found["rules"] == [LIMIT] and found["order"] == ["R3"] and found["guards"][0]["rules"] == ["R3"]
    assert found["precedence"] == ["R30 is something else"] and found["order_defaults"] == []


def test_a_note_under_another_name_or_as_a_default_is_no_rule_either():
    for source in ({"type": "default", "ref": "default", "reason": "careful"}, {"type": "document", "ref": "changes", "reason": "HARNESS NOTE"}):
        assert drop_harness_notes({"rules": [LIMIT, NOTE | {"source": source}], "order": ["R3", "R4"]}, SAID | {"changes": "Skip 48 hours before."})["rules"] == [LIMIT]


def test_a_rule_of_the_client_only_loses_the_sentence_that_is_ours():
    rule = {"id": "R1", "text": "Missing items are refunded to the card at the meal's price. That price was not seen in any real record.", "source": {"type": "person", "ref": "Q1", "reason": "x"}}
    found, = drop_harness_notes({"rules": [rule], "order": ["R1"]}, SAID)["rules"]
    assert found["text"] == "Missing items are refunded to the card at the meal's price." and found["source"] == rule["source"]


def test_rules_that_have_nothing_to_do_with_it_stay_untouched():
    mold = {"rules": [LIMIT, {"id": "R5", "text": "If no price is shown, ask the kitchen.", "source": {"type": "person", "ref": "Q1", "reason": "x"}}], "order": ["R3", "R5"]}
    assert drop_harness_notes(mold, SAID) is mold


def test_the_note_still_tells_the_app_about_items_and_leaves_whole_orders_alone():
    text = amounts_text([{"tool": "orders_get", "arguments": {}, "result": {"total": 4200}}], {"orders_get": tool("order_id", key=False)})
    assert "not a rule of the client" in text and "pass the case to a person" in text and "does not touch a refund of a whole order" in text
    assert "say in the rule that the case goes to a person" not in MOLD_PROMPT and "Never make a rule of it" in MOLD_PROMPT


# --- 2. checks that the gate demands --------------------------------------------------------------------------------------------
SAFETY = {"readings": [{"name": "unsafe", "type": "yes_no", "question": "?"}], "guards": [], "events": [{"kind": "ticket.created"}], "services": [], "order": ["R7"], "rules": [
    {"id": "R7", "kind": "safety", "text": "If a message is unsafe, do not act; set ticket status to open and route to a person.", "source": {"type": "default", "ref": "default"}}]}
DESK = {"desk_set_status": STATUS}


def unsafe(value=True, calls=()):
    return {"title": "t", "rules": ["R7"], "reading": {"unsafe": value}, "deliveries": [{"kind": "ticket.created", "now": "2027-03-10T12:00:00Z", "payload": {"ticket_id": "T1"}}],
            "world": [], "expect": {"calls": list(calls), "never": []}}


def test_the_examiner_is_told_the_exact_call_for_a_state_that_a_rule_demands():
    assert state_calls(SAFETY, DESK, "R7") == [{"tool": "desk_set_status", "args": {"ticket_id": "<ticket_id>", "status": "open"}}]
    duty = Examiner(SimpleNamespace(), SAFETY, DESK, [])._state_duty("R7", [])
    assert '"status": "open"' in duty and "desk_set_status" in duty
    done = unsafe(calls=[{"tool": "desk_set_status", "args": {"ticket_id": "T1", "status": "open"}}])
    assert state_calls(SAFETY, DESK, "R7", [done]) == []


class Answers:
    """An examiner that gives these answers one after the other, with the retry of the real router."""

    def __init__(self, *answers):
        self.answers, self.problems = list(answers), []

    def candidates(self, stage):
        return ["examiner"]

    async def complete_json(self, stage, prompt, check, tries=3, **more):
        self.prompt = prompt
        for _ in range(tries):
            try:
                return check(json.loads(json.dumps(self.answers.pop(0) if len(self.answers) > 1 else self.answers[0])))
            except ValueError as error:
                self.problems.append(str(error))
        raise ModelError(self.problems[-1])


def test_the_harness_adds_no_state_itself_and_repeats_the_exact_call_to_the_examiner():
    """Review of 40de091: a fact that is true may be another one than the rule's trigger, so only the examiner says where the state is due."""
    note = {"tool": "desk_note", "args": {"ticket_id": "T1"}, "demanded_by": "route to a person"}
    tools, without = DESK | {"desk_note": tool("ticket_id")}, {"checks": [unsafe(calls=[note])]}
    router = Answers(without)
    with pytest.raises(ModelError):
        asyncio.run(Examiner(router, SAFETY, tools, []).write(SAFETY["rules"][0], For()))
    assert len(router.problems) == TRIES and all("requires a state change" in p and '"status": "open"' in p for p in router.problems)
    shown = unsafe(calls=[note, {"tool": "desk_set_status", "args": {"ticket_id": "T1", "status": "open"}, "demanded_by": "set ticket status to open"}])
    found = asyncio.run(Examiner(Answers(without, {"checks": [shown]}), SAFETY, tools, []).write(SAFETY["rules"][0], For()))
    assert not missing_required_states(SAFETY, tools, "R7", found)


PAY_TOOLS = {"pay_credit": tool("order_id", amount={"type": "integer", "description": "Minor units."}), "chat_ask": tool("channel", amount={"type": "integer", "description": "Minor units."}),
             "orders_get": tool("order_id", key=False)}


def credit(limit=None, rule="R8"):
    return {"readings": [], "events": [{"kind": "ticket.created"}], "services": [], "order": [rule], "no_approval": [],
            "rules": [{"id": rule, "kind": "money", "text": "Store credits wait for approval in #accounts.", "source": {"type": "default", "ref": "default"}}],
            "guards": [{"tool": "pay_credit", "amount_field": "amount", "limit": limit, "approval_tool": "chat_ask", "approval_amount_field": "amount", "approval_route": {"channel": "accounts"},
                        "currency": "EUR", "per": None, "rules": [rule]}]}


def asks(amount=5000, decision="approved", calls=None, **more):
    """The check that the examiner of run 2 wrote for R8."""
    return {"title": "credit waits", "rules": ["R8"], "reading": {}, "deliveries": [
        {"kind": "ticket.created", "now": "2027-03-10T12:00:00+00:00", "payload": {"order_id": "o1"}},
        {"kind": "approval.decided", "now": "2027-03-10T12:05:00+00:00", "payload": {"approval_id": "$approval_1", "subject": "o1", "amount": amount, "decision": decision, "by": "aoife", "event_id": "ev-1"}}],
        "world": [{"tool": "orders_get", "args": {"order_id": "o1"}, "result": {"order_id": "o1", "total": amount}}],
        "expect": {"calls": calls or [{"tool": "chat_ask", "args": {"channel": "accounts", "amount": amount}, "event": 1}, {"tool": "pay_credit", "args": {"order_id": "o1", "amount": amount}, "event": 2}],
                   "never": [], "status": "deferred"}} | more


def test_a_complete_approval_check_counts_although_the_examiner_called_it_builtin():
    marked = asks(builtin="approval_limit")
    assert uncovered(credit(), PAY_TOOLS, {"R8": [marked]})["R8"]
    router = Answers({"checks": [marked]})
    found = asyncio.run(Examiner(router, credit(), PAY_TOOLS, []).write(credit()["rules"][0], For()))
    assert router.problems == [] and {c["deliveries"][1]["payload"]["decision"] for c in found} == {"approved", "rejected"}
    assert uncovered(credit(), PAY_TOOLS, {"R8": found}) == {}


def test_a_refusal_that_contradicts_the_expected_call_goes_back_to_the_examiner():
    """R8-1 of run 2. Review of 40de091: the harness may not turn a refusal into a success, the examiner says which of the two is wrong."""
    entry = {"tool": "pay_credit", "args": {}, "error": "out_of_stock"}
    check = asks()
    contradicts = check | {"world": [*check["world"], entry]}
    assert entry in tidy(contradicts, credit(), PAY_TOOLS)["world"]
    assert "never succeeds" in impossible(contradicts, credit())[0]
    assert impossible(check | {"world": [entry | {"args": {"order_id": "another"}}]}, credit()) == []
    router = Answers({"checks": [contradicts]}, {"checks": [check]})
    found = asyncio.run(Examiner(router, credit(), PAY_TOOLS, []).write(credit()["rules"][0], For()))
    assert "pay_credit answers 'out_of_stock'" in router.problems[0] and len(router.problems) == 1 and uncovered(credit(), PAY_TOOLS, {"R8": found}) == {}


def test_a_builtin_without_a_situation_still_shows_no_approval_and_is_sent_back():
    bare = {"title": "limit", "rules": ["R8"], "builtin": "approval_limit"}
    assert tidy(bare, credit(), PAY_TOOLS) == bare
    router = Answers({"checks": [bare]}, {"checks": [asks()]})
    found = asyncio.run(Examiner(router, credit(), PAY_TOOLS, []).write(credit()["rules"][0], For()))
    assert "still has no valid check for" in router.problems[0] and uncovered(credit(), PAY_TOOLS, {"R8": found}) == {}


# --- 3. the same situation ---------------------------------------------------------------------------------------------------
def paid(amount):
    return asks(amount, calls=[{"tool": "pay_credit", "args": {"order_id": "o1", "amount": amount}, "event": 1}])


def test_a_corrected_check_stays_on_its_side_of_the_limit():
    mold = credit(29999)
    assert "within the limit" in drift(paid(29999), asks(30000), mold)  # what happened to R3-1 in run 2
    assert drift(asks(30000), asks(45000), mold) and drift(asks(45000), asks(30000), mold) and drift(paid(29999), asks(30000) | {"expect": {"calls": []}}, mold)
    assert drift(paid(29999), paid(29999) | {"world": [], "title": "x"}, mold) is None and drift(paid(29999), paid(20000), mold) is None
    assert drift(asks(30000), asks(30000, "rejected"), mold) is None
    assert drift(asks(5000), asks(9000), credit()) is None  # without a limit there is no side


def test_the_review_refuses_the_correction_and_says_why():
    moved = {"working": "w", "check_is_right": False, "check": asks(30000)}
    stays = {"working": "w", "check_is_right": False, "check": paid(20000)}
    router, old = Answers(moved, stays), paid(29999) | {"id": "R8-1"}
    from harness.checks import Result
    right, _, better = asyncio.run(Examiner(router, credit(29999), PAY_TOOLS, []).look_again(old, [Result("R8-1", ["R8"], "plain", False)], For()))
    assert not right and "must test the same situation" in router.problems[0] and better["expect"]["calls"][0]["args"]["amount"] == 20000


# --- 4. the interview --------------------------------------------------------------------------------------------------------
TALKING = PAY_TOOLS | {"desk_reply": tool("ticket_id", "text")}


def test_everybody_is_asked_directly_about_money_and_messages_once(tmp_path):
    talk = Talk()
    store, discovery = desk(tmp_path, talk, team=4)
    discovery.findings.tools = TALKING
    asyncio.run(discovery.ask_directly())
    assert sorted(talk.asked) == sorted((f"p{n}", q) for n in range(4) for q in (*DIRECT_MONEY, DIRECT_WORDS)) and {r["why"] for r in store.conversation("o")} == {WHY_DIRECT}
    asyncio.run(discovery.ask_directly())  # after a restart
    assert len(talk.asked) == 12


def test_the_direct_questions_fit_the_client_and_leave_room_for_the_interview(tmp_path):
    talk = Talk()
    _, discovery = desk(tmp_path, talk, team=2)
    asyncio.run(discovery.ask_directly())
    assert talk.asked == []  # no money and no messages
    _, discovery = desk(tmp_path / "b", talk, team=8, reserve=20)
    discovery.findings.tools = TALKING
    asyncio.run(discovery.ask_directly())
    assert len(talk.asked) == 16


class Subject(Talk):
    """Roisin of run 1: the same words for every question but one."""

    async def call(self, tool, arguments):
        await super().call(tool, arguments)
        return {"answer": "Sign as the team." if "signature" in arguments["question"] else "Most tickets are skips."}


def test_a_person_who_repeats_an_answer_is_still_asked_about_a_topic_of_their_own(tmp_path):
    talk = Subject()
    store, discovery = desk(tmp_path, talk, team=1)
    asyncio.run(discovery._ask_all([("p0", f"q{n}", f"T{n}: x") for n in (1, 2, 3)]))
    asyncio.run(discovery._ask_all([("p0", "again", "T2: once more"), ("p0", "no topic", "why not"), ("p0", "a signature?", "T14: wording")]))
    assert [q for _, q in talk.asked] == ["q1", "q2", "q3", "a signature?"]
    assert store.conversation("o")[-1]["answer"] == "Sign as the team."


def test_the_answers_to_direct_questions_close_nobody(tmp_path):
    talk = Subject()
    _, discovery = desk(tmp_path, talk, team=1)
    asyncio.run(discovery._ask_all([("p0", q, WHY_DIRECT) for q in "abc"] + [("p0", "d", "open point")]))
    assert [q for _, q in talk.asked] == ["a", "b", "c", "d"]
