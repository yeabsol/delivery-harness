"""One group of regressions for each defect that the independent review confirmed in commit 2598bf8."""

import asyncio
import sys

import pytest
from test_pipeline import ASK, GOOD, MOLD, PAY, STATUS, TOOLS, Services, fresh, rule, situation, store_in
from test_shared_improvements import EnvelopeWorld, Talk, desk, envelope, through

from harness.checks import Bench, check_checks, closed_states, conflict, money_tools
from harness.consent import note_event
from harness.discovery import LOST, TOPICS, reply_text, topic_problem, unanswered, usable
from harness.gateway import Gateway, Instance, NotNow, Refusal
from harness.mold import Guard, check_mold, render, speaks_of_approval
from harness.pipeline import SKELETON, _report
from harness.world import (DEFAULT_TRANSIENT, OperationLog, WorldOutcomeUnknown, WorldUnavailable, _opened, _Refused,
                           _Rejected, _Unconfirmed)

GUARD = MOLD["guards"][0] | {"rules": ["R2"]}


def checked(check, about="R1", mold=MOLD, tools=TOOLS):
    return check_checks({"checks": [fresh(check)]}, rule_ids={r["id"] for r in mold["rules"]}, about=about, mold=mold, tools=tools, samples=[])


# --- 1. Approval -------------------------------------------------------------------------------------------------------------
def mold_with(text="Above 12000 cents needs approval.", guards=(), source=None):
    changed = fresh(MOLD)
    changed["rules"] = [rule("R2", text, "money", source) if r["id"] == "R2" else r for r in changed["rules"]]
    return changed | {"guards": list(guards)}


def problems(mold):
    with pytest.raises(ValueError) as error:
        check_mold(mold, TOOLS, 1, set())
    return str(error.value)


DEFAULT = {"type": "default", "ref": "", "reason": "careful"}


@pytest.mark.parametrize("source", [None, DEFAULT])
def test_an_approval_rule_without_a_guard_is_refused_also_as_a_default(source):
    assert "['R2'] speak of an approval, but no guard names them" in problems(mold_with(source=source))


@pytest.mark.parametrize("change,reason", [
    ({"limit": True}, "limit must be a number"), ({"limit": float("nan")}, "limit must be a number"), ({"limit": -1}, "limit must be a number"),
    ({"limit": "12000"}, "limit must be a number"), ({"limit": 15000}, "no confirmed rule"), ({"tool": "loans_get", "amount_field": "loan_id"}, "not a service that changes"),
    ({"approval_tool": PAY}, "must be another service"), ({"rules": ["R9"]}, "there is no ['R9']"), ({"rules": []}, "must name the rules"),
    ({"limit": None, "amount_field": None}, "name its amount argument"), ({"approval_amount_field": None}, "name the amount argument")])
def test_a_guard_that_would_not_protect_is_refused(change, reason):
    assert reason in problems(mold_with(guards=[GUARD | change]))


def test_a_limit_that_only_a_default_states_is_not_a_settled_limit():
    assert "no confirmed rule" in problems(mold_with(source=DEFAULT, guards=[GUARD]))
    held = mold_with(source=DEFAULT, guards=[GUARD | {"limit": None}])
    assert check_mold(held, TOOLS, 1, set())
    assert "NOT SETTLED: every use" in render(held | {"version": "1", "client": "c", "order_id": "o", "run_id": "r"})


def test_which_rules_speak_of_an_approval():
    for text in ("Ana signs off every credit.", "Never pay more than 50 without approval.", "Refunds must be authorised by finance.",
                 "Small refunds need no approval; larger ones need approval.", "The manager decides on refunds above 100."):
        assert speaks_of_approval(text), text
    for text in ("Pay the whole deposit.", "Refunds up to 100 need no approval.", "A refund does not require approval.", "Tell the member."):
        assert not speaks_of_approval(text), text


def gateway_with(tmp_path, *guards):
    store, services = store_in(tmp_path), Services()
    instance = Instance("p", "1.0.0", services, list(guards), store, "run")
    gateway = Gateway(None)
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1.0.0")

    def act(tool, once, approval_id=None, approves=None, **arguments):
        return asyncio.run(gateway.perform(
            instance, "act", {"tool": tool, "once": once, "approval_id": approval_id, "approves": approves, "arguments": arguments}, "rq"))
    return store, services, act


def test_without_settled_terms_every_payment_waits_for_a_person(tmp_path):
    store, services, act = gateway_with(tmp_path, Guard(PAY, "amount", None, ASK, "amount", approval_route={"channel": "c"}))
    with pytest.raises(Refusal) as error:
        act(PAY, "m1", loan_id="L", amount=1)
    assert error.value.code == "approval_required" and services.done == []
    act(ASK, "m1", channel="c", subject="s", amount=100, approves={"tool": PAY, "once": "m1", "arguments": {"loan_id": "L", "amount": 100}})
    with pytest.raises(Refusal):
        act(PAY, "m1", approval_id="ap-1", loan_id="L", amount=100)  # asked, but nobody has decided
    store.decide_approval("p", "ap-1", "approved", {})
    with pytest.raises(Refusal):
        act(PAY, "m1", approval_id="ap-1", loan_id="L", amount=101)
    act(PAY, "m1", approval_id="ap-1", loan_id="L", amount=100)
    assert [t for t, *_ in services.done] == [ASK, PAY]


def test_when_no_service_can_ask_the_action_never_happens(tmp_path):
    _, services, act = gateway_with(tmp_path, Guard(PAY, "amount", None, None, None))
    with pytest.raises(Refusal, match="a person has to take the case"):
        act(PAY, "m1", approval_id="invented", loan_id="L", amount=1)
    assert services.done == []


# --- 2. Service outcomes -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [
    None, "", {}, envelope(None), envelope(""), {"ok": True, "data": None, "error": None}, {"ok": "yes", "data": {"done": 1}},
    envelope({"ok": False}), envelope({"success": False}), envelope({"error": {"code": None}}), envelope({"status": "failed"}),
    {"ok": False, "data": None, "error": {"code": ["x"]}}, {"ok": False, "data": None, "error": {"code": {"a": 1}}},
    {"ok": False, "data": None, "error": {"code": 500}}, {"ok": False, "data": None, "error": {"code": True}}, {"ok": False, "error": "internal_error"}])
def test_an_unclear_answer_to_a_change_is_neither_a_success_nor_a_refusal(answer):
    with pytest.raises((_Unconfirmed, _Refused)):
        _opened(answer, DEFAULT_TRANSIENT, "service")


def test_a_clear_refusal_inside_a_successful_envelope_is_a_refusal():
    for inner in ({"error": {"code": "out_of_stock"}}, {"ok": False, "code": "out_of_stock"}, {"ok": False, "error": "out_of_stock"}):
        with pytest.raises(_Rejected, match="out_of_stock"):
            _opened(envelope(inner), DEFAULT_TRANSIENT, "service")


def test_acknowledgements_of_control_steps_are_a_success():
    for answer, value in (({"ok": True, "data": None, "error": None}, {"ok": True}), ({"ok": True, "data": {"state": "complete"}}, {"state": "complete"}),
                          ({"ok": True, "data": {}, "error": None}, {}), ({"ok": True}, {"ok": True})):
        assert _opened(answer, DEFAULT_TRANSIENT, "control") == value
    with pytest.raises(_Rejected, match="not_ready"):
        _opened({"ok": False, "data": None, "error": {"code": "not_ready"}}, DEFAULT_TRANSIENT, "control")
    assert _opened(envelope(None), DEFAULT_TRANSIENT) is None  # a read may find nothing


def test_an_unconfirmed_payment_stays_open_and_is_repeated_with_its_key(tmp_path):
    """From the generated app's call to the service and back, over real MCP."""
    unclear = envelope(None)
    world = EnvelopeWorld(unclear, unclear, envelope({"refund_id": "rf-1", "status": "settled"}))
    store = store_in(tmp_path)
    note_event(store, "p", "rq", "message.created", {"message_id": "M-1"}, "1.0.0")

    async def work(live):
        instance, gateway = Instance("p", "1.0.0", live, [], store, "run"), Gateway(None)
        body = {"tool": "refund", "once": "case", "arguments": {}}
        with pytest.raises(NotNow):
            await gateway.perform(instance, "act", body, "rq")
        assert store.one("SELECT state FROM business_actions")["state"] == "started"
        for _ in range(2):
            assert await gateway.perform(instance, "act", body, "rq") == {"refund_id": "rf-1", "status": "settled"}
    through(world, work)
    assert world.keys == ["p/refund/case"] * 3
    assert store.one("SELECT state FROM business_actions")["state"] == "done"


def test_a_refusal_after_a_lost_answer_does_not_erase_the_first_attempt(tmp_path):
    world = EnvelopeWorld(envelope({}, status="unavailable"), {"ok": False, "data": None, "error": {"code": "already_refunded"}})
    store = store_in(tmp_path)
    note_event(store, "p", "rq", "message.created", {"message_id": "M-1"}, "1.0.0")

    async def work(live):
        with pytest.raises(Refusal):
            await Gateway(None).perform(Instance("p", "1.0.0", live, [], store, "run"), "act", {"tool": "refund", "once": "case", "arguments": {}}, "rq")
    through(world, work)
    assert store.one("SELECT state FROM business_actions")["state"] == "started"


# --- 3. Release gate ------------------------------------------------------------------------------------------------------------------
@pytest.mark.skipif(sys.platform != "linux", reason="the jail needs Linux")
def test_a_wrong_answer_status_fails_the_check_and_stays_private(tmp_path):
    (tmp_path / "app").mkdir()
    for name in ("__init__.py", "kit.py", "server.py"):
        (tmp_path / "app" / name).write_text((SKELETON / "app" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "app" / "logic.py").write_text(GOOD, encoding="utf-8")
    check = checked(situation("damaged", ["R3"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY]), "R3")[0] | {"id": "R3-1"}
    right = fresh(check)
    right["expect"]["status"], check["expect"]["status"] = "handled", "deferred"

    async def go():
        gateway = Gateway(None)
        async with gateway.serving(), Bench(tmp_path, gateway, MOLD, TOOLS, [], "1.0.0") as bench:
            return [await bench.run(c, "plain") for c in (right, check)]
    good, wrong = asyncio.run(go())
    assert good.passed and not wrong.passed
    assert "deferred" in " ".join(wrong.private) and "deferred" not in " ".join(wrong.problems)
    report = _report(MOLD, [wrong], {"R3": [check]}, TOOLS)
    assert "status that the app answered is not what these rules require" in report and "deferred" not in report


def test_only_real_answer_statuses_can_be_expected():
    case = situation("x", ["R3"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY])
    case["expect"]["status"] = "solved"
    with pytest.raises(ValueError, match="expect.status must be"):
        checked(case, "R3")


# --- 4. Examiner validity ------------------------------------------------------------------------------------------------------------------
def test_two_times_of_one_day_are_two_situations():
    one = checked(situation("a", ["R1"], {}, [(PAY, {"amount": 5000})]))[0]
    two = fresh(one)
    two["expect"]["calls"][0]["args"]["amount"] = 0
    money = money_tools(TOOLS, MOLD)
    assert "different payments" in conflict(one, two, MOLD, money)
    two["deliveries"][0]["now"] = "2027-01-12T15:00:00+03:00"  # the same moment, written in another zone
    assert "different payments" in conflict(one, two, MOLD, money)
    two["deliveries"][0]["now"] = "2027-01-12T12:00:01+00:00"
    assert conflict(one, two, MOLD, money) is None


@pytest.mark.parametrize("text,quote,fine", [
    ("Set it to with_staff, then to solved when the member was called.", "set it to with_staff, then to solved", True),
    ("Set it to solved, then to with_staff if they complain.", "set it to solved, then to with_staff", False),  # the other direction
    ("Damaged tools go to with_staff and the desk calls.", "damaged tools go to with_staff", False),  # no sequence
    ("Set it to solved, or to with_staff if it is damaged.", "set it to solved, or to with_staff", False),  # alternatives
    ("While staff look at the tool the message is with_staff.", "while staff look at the tool the message is with_staff", True),
    ("Never set with_staff before solved in such a case.", "never set with_staff before solved", False),
    ("Set it to with_staff, then to solved when the member was called.", "because staff look at it first", False)])
def test_a_citation_must_support_this_transition_in_this_order(text, quote, fine):
    mold = fresh(MOLD)
    mold["rules"][2]["text"] = text
    case = situation("x", ["R3"], {"damaged": True}, [(STATUS, {"message_id": "m1", "status": "with_staff"}),
                                                     (STATUS, {"message_id": "m1", "status": "solved"})], [PAY])
    case["expect"]["calls"][0]["demanded_by"] = quote
    if fine:
        assert checked(case, "R3", mold=mold)
    else:
        with pytest.raises(ValueError, match="same record is expected to end"):
            checked(case, "R3", mold=mold)


def test_a_citation_must_come_from_a_rule_of_this_check():
    mold = fresh(MOLD)
    mold["rules"][0]["text"] = "Set it to with_staff, then to solved."
    case = situation("x", ["R3"], {"damaged": True}, [(STATUS, {"message_id": "m1", "status": "with_staff"}),
                                                     (STATUS, {"message_id": "m1", "status": "solved"})], [PAY])
    case["expect"]["calls"][0]["demanded_by"] = "set it to with_staff, then to solved"
    with pytest.raises(ValueError, match="same record is expected to end"):
        checked(case, "R3", mold=mold)


def test_a_state_without_a_sample_is_invalid_only_if_the_schema_rules_it_out():
    case = situation("x", ["R1"], {}, [(PAY, {"amount": 5000})])
    case["world"][0]["result"]["status"] = "archived"
    assert checked(fresh(case))
    closed = {"type": "object", "properties": {"message": {}, "status": {"anyOf": [{"enum": ["new", "solved"]}, {"type": "null"}]}}}
    tools = TOOLS | {"desk_get_message": TOOLS["desk_get_message"] | {"output_schema": closed}}
    assert closed_states("desk_get_message", "status", tools) == {"new", "solved"}
    with pytest.raises(ValueError, match="not one of the states"):
        checked(fresh(case), tools=tools)
    free = {"type": "object", "properties": {"status": {"type": "string"}}}
    assert checked(fresh(case), tools=TOOLS | {"desk_get_message": TOOLS["desk_get_message"] | {"output_schema": free}})


# --- 5. Discovery evidence ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("reply", [None, "", "  \n", "...", "null", {}, [], 7, {"answer": ""}, {"answer": None}, {"answer": ["x"]}, {"data": {"answer": " "}},
                                   {"error": {"message": "busy"}}, {"ok": False, "message": "no"}, '{"answer": ', "{}", {"answer": {"a": 1}}])
def test_a_blank_or_broken_reply_is_unanswered(tmp_path, reply):
    class Client:
        async def call(self, tool, arguments):
            return reply
    store, discovery = desk(tmp_path, Client(), team=1)
    asyncio.run(discovery.survey())
    rows = store.conversation("o")
    assert len(rows) == 2 and all(unanswered(r) for r in rows) and usable(rows) == set()


def test_readable_replies_are_kept():
    for reply in ("Yes.", {"answer": "Yes."}, {"data": {"text": "Yes."}}, '{"answer": "Yes."}'):
        assert reply_text(reply) == "Yes."


def test_a_topic_needs_a_source_that_exists_and_says_something():
    rows = [{"seq": 1, "answer": LOST}, {"seq": 2, "answer": "Ten days."}]
    assert topic_problem("Q2", rows, set()) is None and topic_problem("see Returns", rows, {"Returns"}) is None
    assert topic_problem("NOBODY KNOWS", rows, set()) is None  # openly open
    for where, why in (("Q9", "there is no Q9"), ("Q1", "Q1 got no answer"), ("Q1, Q2", "Q1 got no answer"), ("settled", "names no answer"), ("", "names no")):
        assert why in topic_problem(where, rows, set())
    with pytest.raises(ValueError, match="no answer Q1 that could be used"):
        check_mold(fresh(MOLD), TOOLS, usable(rows), set())


def test_what_the_interview_never_settled_is_carried_into_the_mold(tmp_path):
    class Scripted:
        async def complete_json(self, stage, prompt, check, **_):
            if "You prepare the specification" in prompt:
                plan = {"topics": dict.fromkeys(TOPICS, "Q1") | {"T3": "Q77"}, "ask": [], "look": []}
                found = check(plan)
                assert found["topics"]["T3"] == "NOT SETTLED: there is no Q77"
                return found
            assert "- " + TOPICS["T3"] in prompt.partition("NOT SETTLED WHEN THE QUESTIONS ENDED")[2]
            return {"rules": []} if stage == "mold" else []
    _, discovery = desk(tmp_path, Talk(), Scripted(), team=1)

    async def go():
        await discovery.survey()
        await discovery.interview()
        return await discovery.make_mold("1.0.0")
    mold = asyncio.run(go())
    assert mold["unsettled_topics"] == [TOPICS["T3"]] and any(TOPICS["T3"] in p for p in mold["open_points"])


def test_without_any_round_every_topic_is_open(tmp_path):
    class Scripted:
        async def complete_json(self, stage, prompt, check, **_):
            return {"rules": []} if stage == "mold" else []
    _, discovery = desk(tmp_path, Talk(), Scripted(), team=1, reserve=58)  # both allowed questions are the suggested ones

    async def go():
        await discovery.survey()
        await discovery.interview()
        return await discovery.make_mold("1.0.0")
    assert asyncio.run(go())["unsettled_topics"] == list(TOPICS.values())


# --- 6. Question budget ---------------------------------------------------------------------------------------------------------------------
def again(store, client, old, **options):
    from harness.discovery import Discovery
    from harness.routing import For
    return Discovery(store, None, client, old.order, For(), old.findings, lambda _: None, **options)


def test_a_question_that_was_on_its_way_at_a_crash_stays_counted_and_is_not_repeated(tmp_path):
    class Dies(Talk):
        async def call(self, tool, arguments):
            self.asked.append((arguments["persona_id"], arguments["question"]))
            raise KeyboardInterrupt
    store, first = desk(tmp_path, dies := Dies(), team=1)
    try:
        asyncio.run(first._ask("p0", "a", "why"))
    except KeyboardInterrupt:
        pass
    assert len(dies.asked) == 1 and store.conversation("o") == [] and store.questions_used("o") == 1
    talk = Talk()
    second = again(store, talk, first, reserve=58)  # two questions in all
    asyncio.run(second._ask_all([("p0", "A ?", "again"), ("p0", "b", ""), ("p0", "c", "")]))
    assert talk.asked == [("p0", "b")]  # a is uncertain, c is above the limit
    assert [(r["question"], unanswered(r)) for r in store.conversation("o")] == [("a", True), ("b", False)]


def test_an_answer_that_was_stored_before_the_crash_is_used(tmp_path):
    store, first = desk(tmp_path, Talk(), team=1)
    arguments = {"persona_id": "p0", "question": "a"}
    store.reserve_question("o", "p0", "a", "why", 60)
    with OperationLog(store, "p", "o").record("ask_person", arguments, was_sent=lambda: True) as entry:
        entry.result = {"value": {"answer": "Ten days."}}
    talk = Talk()
    asyncio.run(again(store, talk, first)._ask("p0", "a", ""))
    assert talk.asked == [] and [r["answer"] for r in store.conversation("o")] == ["Ten days."]


def test_only_a_question_that_never_left_may_be_asked_again(tmp_path):
    talk = Talk({"a": WorldUnavailable("no connection"), "b": WorldOutcomeUnknown("lost")})
    store, discovery = desk(tmp_path, talk, team=1)
    with pytest.raises(WorldUnavailable):
        asyncio.run(discovery._ask("p0", "a", ""))
    assert store.questions_used("o") == 0
    asyncio.run(discovery._ask("p0", "b", ""))
    del talk.fail["a"], talk.fail["b"]
    later = again(store, talk, discovery)
    asyncio.run(later._ask_all([("p0", "a", ""), ("p0", "b", "")]))
    assert [q for _, q in talk.asked] == ["a", "b", "a"] and store.questions_used("o") == 2


def test_replanning_cannot_pass_the_limit(tmp_path):
    store, first = desk(tmp_path, talk := Talk(), team=4, reserve=55)
    asyncio.run(first.survey())
    for _ in range(3):
        asyncio.run(again(store, talk, first, reserve=55)._ask_all([(f"p{n}", f"new {n}", "") for n in range(4)]))
    assert len(talk.asked) == 5 == store.questions_used("o")
