"""What rehearsal M showed. Its gate refused a product that was right, because the harness had spoiled three checks."""

import asyncio

import pytest
from test_pipeline import ASK, MOLD, PAY, TOOLS, fresh, rule

import rehearsal_world
from harness.checks import base_for, base_records, check_checks
from rehearsal_world import DeliveryTraffic, RehearsalWorld

L900 = {"loan_id": "L-900", "member_email": "ana@example.test", "tool": "hand saw", "deposit": 4000, "due_on": "2027-03-01", "returned_on": "2027-03-01", "damaged": False, "refunded": 0}
L901 = L900 | {"loan_id": "L-901", "member_email": "bo@example.test", "tool": "tile cutter", "deposit": 18000, "returned_on": "2027-03-04"}
MESSAGE = {"message_id": "P-1", "status": "new", "message": {"from": "ana@example.test"}, "text": "loan L-900"}
SAMPLES = [{"tool": "loans_get", "arguments": {"loan_id": "L-900"}, "result": L900}, {"tool": "loans_get", "arguments": {"loan_id": "L-901"}, "result": L901},
           {"tool": "desk_get_message", "arguments": {"message_id": "P-1"}, "result": MESSAGE}]
RULES = [rule("R1", "On time and undamaged: the whole deposit.", "money"), rule("R2", "Above 12000 cents needs approval in the channel deposit-desk.", "money"),
         rule("R3", "If the approval is rejected, set the message to with_staff."), rule("R4", "Every reply is friendly and is signed with Juniper Desk.")]


def looked(expect, deliveries=None, world=None, rules=("R1",), mold=None):
    check = {"title": "t", "rules": list(rules), "reading": {"injury": False, "loan_id": "L-900"}, "world": world or [], "expect": expect,
             "deliveries": deliveries or [{"kind": "message.created", "now": "2027-03-01T12:00:00Z", "payload": {"message_id": "P-1"}}]}
    mold = mold or fresh(MOLD) | {"rules": fresh(RULES)}
    return check_checks({"checks": [check]}, rule_ids={r["id"] for r in mold["rules"]}, about=rules[0], mold=mold, tools=TOOLS, samples=SAMPLES)[0]


def test_a_field_that_the_check_leaves_out_comes_from_the_same_record():
    assert base_records(SAMPLES)["loans_get"]["result"] == L901  # the longest answer, which was written into every loan
    pay = {"calls": [{"tool": PAY, "args": {"loan_id": "L-900", "amount": 4000}, "event": 1}]}
    found = looked(pay, world=[{"tool": "loans_get", "args": {"loan_id": "L-900"}, "result": {"returned_on": "2027-02-28"}}])
    assert next(w for w in found["world"] if w["tool"] == "loans_get")["result"] == L900 | {"returned_on": "2027-02-28"}


def test_event_fixtures_reuse_the_discovered_record_without_overwriting_explicit_fixtures():
    deliveries = [{"kind": "message.created", "now": "2027-03-01T12:00:00Z",
                   "payload": {"message_id": "P-1", "loan_id": loan}} for loan in ("L-900", "L-901", "L-900")]
    pay = {"calls": [{"tool": PAY, "args": {"loan_id": "L-900", "amount": 4000}, "event": 1}]}
    implicit = looked(fresh(pay), deliveries=fresh(deliveries))
    explicit = looked(fresh(pay), deliveries=fresh(deliveries), world=[
        {"tool": "loans_get", "args": {"loan_id": "L-900"}, "result": {"returned_on": "2027-02-28"}},
    ])
    assert [w["result"] for w in implicit["world"] if w["tool"] == "loans_get"] == [L900, L901]
    assert [w["result"] for w in explicit["world"] if w["tool"] == "loans_get"] == [L900 | {"returned_on": "2027-02-28"}, L901]


def test_a_record_that_nobody_has_seen_has_its_own_number():
    pay = {"calls": [{"tool": PAY, "args": {"loan_id": "L-77", "amount": 500}, "event": 1}]}
    found = looked(pay, world=[{"tool": "loans_get", "args": {"loan_id": "L-77"}, "result": {"deposit": 500}}])
    result = next(w for w in found["world"] if w["tool"] == "loans_get")["result"]
    assert (result["loan_id"], result["deposit"]) == ("L-77", 500)


def rejected(*more, rules=("R3", "R4"), mold=None, status="handled"):
    calls = [{"tool": ASK, "args": {"amount": 18000}, "event": 1}, {"tool": "desk_set_status", "args": {"message_id": "P-1", "status": "with_staff"}, "event": 2}, *more]
    return looked({"calls": calls, "never": [PAY], "status": status}, rules=rules, mold=mold,
                  world=[{"tool": "loans_get", "args": {"loan_id": "L-900"}, "result": {"deposit": 18000}}], deliveries=[
        {"kind": "message.created", "now": "2027-03-01T12:00:00Z", "payload": {"message_id": "P-1"}},
        {"kind": "approval.decided", "now": "2027-03-02T12:00:00Z", "payload": {"approval_id": "$approval_1", "decision": "rejected", "amount": 18000, "by": "olek", "event_id": "ev-1"}}])


def test_the_answer_to_an_event_that_waits_for_an_approval_is_deferred():
    assert rejected()["expect"]["status"] == "deferred"


def test_a_rule_about_the_look_of_replies_demands_none_after_a_rejection():
    reply = {"tool": "desk_reply", "args": {"message_id": "P-1"}, "event": 2, "text_contains": ["Juniper Desk"]}
    for quote in ({}, {"demanded_by": "Every reply is friendly and is signed"}):
        found = rejected(reply | quote)
        assert [c["tool"] for c in found["expect"]["calls"]] == [ASK, "desk_set_status"] and found["not_demanded"] == ["desk_reply"]
    mold = fresh(MOLD) | {"rules": fresh(RULES)}
    mold["rules"][2]["text"] = "If the approval is rejected, set the message to with_staff and tell the member."
    assert len(rejected(reply, mold=mold)["expect"]["calls"]) == 3  # here the rule about the rejection demands it


@pytest.mark.parametrize("problem", [None, "unsigned", "unanswered", "summary", "version"])
def test_shift_verdict_requires_replies_and_the_same_first_answer(monkeypatch, problem):
    async def no_wait(_):
        pass

    monkeypatch.setattr(rehearsal_world.asyncio, "sleep", no_wait)
    world = RehearsalWorld()
    world.completed = {"version": "1.0.0"}
    seen = {}
    for case in ("M-1", "M-2"):
        world.live.messages[case]["replies"].append("D1 refund. Juniper Desk")
    if problem == "unsigned":
        world.live.messages["M-1"]["replies"] = ["Juniper Desk handles refunds. D1 applies."]
    if problem == "unanswered":
        world.live.messages["M-2"]["replies"].clear()

    def judge(repeated):
        return world.reply_report(("M-1", "M-2", "M-7"), staff={"M-7"}) | {
            "payments_right": True, "states_right": 11, "states": 11, "effects_of_repeats": repeated,
        }

    async def deliver(request):
        key = request["request_id"]
        answer = {"request_id": key, "served_by_version": "1.0.0", "status": "handled", "summary": "first"}
        if key in seen:
            assert request == seen[key]
            if problem == "summary":
                answer["summary"] = "changed"
            if problem == "version":
                answer["served_by_version"] = "1.1.0"
        seen[key] = request.copy()
        return answer

    monkeypatch.setattr(world, "judge", judge)
    report = asyncio.run(world.shift(deliver, "product"))
    assert report["result"] == ("PASS" if problem is None else "FAIL")
    assert len(report["same_id_retries"]) == 4
    assert bool(report["retry_mismatches"]) == (problem in ("summary", "version"))
    assert bool(report["unsigned_replies"]) == (problem == "unsigned")
    assert bool(report["unanswered"]) == (problem == "unanswered")


def test_delivery_contract_records_timeout_even_when_the_retry_is_in_time():
    async def run():
        calls = 0

        async def deliver(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.Event().wait()
            return {"request_id": request["request_id"], "served_by_version": "1.0.0", "status": "deferred", "summary": "waiting"}

        traffic = DeliveryTraffic(deliver, "product", "2027-04-08T09:00:00+00:00", 7, deadline_s=0.01)
        await traffic.send("message.created", {"message_id": "M-1"}, "first")
        await traffic.retry("first")
        return traffic.report()

    report = asyncio.run(run())
    assert not report["delivery_contract"] and report["late_deliveries"] == ["first"]
    assert report["delivery_errors"] == {"first": "TimeoutError"}
    assert report["retry_mismatches"] == ["first"]


@pytest.mark.parametrize("arguments, sample", [
    ({"loan_id": "l-900 "}, SAMPLES[0]),
    ({"loan_id": "L-900"}, SAMPLES[0] | {"arguments": {"loan_id": "L-900", "include": "all"}}),
    ({"loan_id": "L-900"}, {"tool": "loans_find", "result": [L900]}),
    ({"loan_id": "L-900"}, {"tool": "loans_find", "result": {"loans": [L900]}}),
    ({"loan_id": "L-900"}, {"tool": "loans_find", "result": {"L-900": {k: v for k, v in L900.items() if k != "loan_id"}}}),
])
def test_fixtures_use_the_discovered_record_even_with_different_arguments_or_service(arguments, sample):
    samples = [sample, *SAMPLES[1:]]
    assert base_for({"tool": "loans_get", "args": arguments}, samples, base_records(samples)) == L900


@pytest.mark.parametrize(("reply", "signed"), [
    ("D1 applies. Juniper Desk.", True),
    ("D1 applies.\n— Juniper Desk! ", True),
    ("D1 applies. (Juniper Desk)", True),
    ("Juniper Desk: D1 applies.", False),
    ("D1 applies. NotJuniper Desk.", False),
])
def test_rehearsal_signature_must_end_the_reply_but_allows_punctuation(reply, signed):
    world = RehearsalWorld()
    world.live.messages["M-1"]["replies"] = [reply]
    assert world.reply_report(["M-1"])["unsigned_replies"] == ([] if signed else ["M-1"])


@pytest.mark.parametrize("repeat", [None, "desk_reply", "desk_set_status", "loans_refund_deposit"])
def test_change_verdict_counts_repeated_effects_during_the_build(monkeypatch, repeat):
    async def no_wait(_):
        pass

    monkeypatch.setattr(rehearsal_world.asyncio, "sleep", no_wait)
    world = RehearsalWorld()
    world.completed = {"version": "1.0.0"}
    amounts = {13: 15000, 14: 2500, 15: 6100, 16: 7000, 17: 14000, 18: 20000}
    stored, pending = {}, {}
    polls = 0

    def act(tool, **args):
        return world.live.call(tool, args | {"idempotency_key": str(len(world.live.effects))})

    def finish(case, amount):
        act("loans_refund_deposit", loan_id=f"L-{100 + case}", amount=amount)
        act("desk_reply", message_id=f"M-{case}", text="D1 applies. Juniper Desk.")
        act("desk_set_status", message_id=f"M-{case}", status="solved")

    finish(1, 4000)  # Leave sufficient balance for the stand-in to accept an incorrect second refund.
    actions = {
        "desk_reply": {"message_id": "M-1", "text": "Juniper Desk: this is a duplicate."},
        "desk_set_status": {"message_id": "M-1", "status": "solved"},
        "loans_refund_deposit": {"loan_id": "L-101", "amount": 1000},
    }

    async def call(tool, args):
        nonlocal polls
        if tool == "submit_order":
            return {"accepted": True, "product_id": "p"}
        if tool == "order_status":
            polls += 1
            if polls > 16:
                world.change_live = {"order_id": args["order_id"], "version": "1.1.0"}
                return {"state": "live"}
            return {"state": "building"}

        key = args["request_id"]
        if key in stored:
            return stored[key]
        payload, status = args["payload"], "handled"
        if args["kind"] == "approval.decided":
            case = pending.pop(payload["approval_id"])
            finish(case, amounts[case])
        else:
            case = int(payload["message_id"].split("-")[-1])
            if case == 1 and repeat and not world.change_live:
                act(repeat, **actions[repeat])
            elif case in amounts and not world.live.messages[payload["message_id"]]["replies"]:
                if case in (13, 18):
                    approval = act("chat_request_approval", channel=rehearsal_world.CHANNEL, subject=f"L-{100 + case}", amount=amounts[case])
                    pending[approval["approval_id"]] = case
                    status = "deferred"
                else:
                    finish(case, amounts[case])
        stored[key] = {"request_id": key, "status": status, "summary": "s", "served_by_version": "1.1.0" if world.change_live else "1.0.0"}
        return stored[key]

    report = asyncio.run(world.change(call, "p", minutes=1))
    assert report["delivery_contract"] and report["sent_while_building"] == 2
    assert report["payments"] == report["expected_payments"]
    assert report["result"] == ("FAIL" if repeat else "PASS")
    assert report["switch_repeats"] == ([{"tool": repeat, **actions[repeat]}] if repeat else [])
    assert report["unsigned_replies"] == (["M-1"] if repeat == "desk_reply" else [])
