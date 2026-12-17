"""What rehearsal M showed. Its gate refused a product that was right, because the harness had spoiled three checks."""

from test_pipeline import ASK, MOLD, PAY, TOOLS, fresh, rule

from harness.checks import base_records, check_checks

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
