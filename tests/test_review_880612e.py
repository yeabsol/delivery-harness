"""Regressions for the independent review of commit 880612e: what an approval covers, when a payment is settled, and what happens at which event."""

import asyncio
import json
from copy import deepcopy

import pytest
from support import RecordingApp, make_live, new_delivery, new_order, running
from test_pipeline import ASK, GOOD, MOLD, PAY, STATUS, TOOLS, Services, decided, finds, fresh, linux, rule, situation, store_in
from test_review_5f1d853 import CENTS, CORRECTED, PENDING, bench, paying_through, policy
from test_shared_improvements import L, look, saved, with_l901_sender

from harness.apps import AppHost, PaymentOpen, note_decision
from harness.approvals import check_approvals, name_proof, service_unit, thresholds
from harness.checks import check_checks, impossible, when_due
from harness.consent import note_event
from harness.contracts import DeliverInput, DeliverOutput
from harness.discovery import older_terms
from harness.gateway import Gateway, Instance, NotNow, Refusal
from harness.mold import Guard, guards, keeps
from harness.payments import note_settlement, proof
from harness.service import Delivery

LIMIT = Guard(PAY, "amount", 12000, ASK, "amount", "USD", approval_route={"channel": "c"})


class Desk:
    """One product on one store, driven by events like the live one."""

    def __init__(self, path, *terms, services=None, version="1", keeps=None, store=None):
        self.store, self.services = store or store_in(path), services or Services()
        self.gateway = Gateway(None)
        self.instance = Instance("p", version, self.services, list(terms) or [LIMIT], self.store, "run", keeps=keeps)
        self.answers = 0
        plain = self.services.act

        async def act(tool, arguments, key):
            answer = await plain(tool, arguments, key)
            if tool == ASK:
                self.answers += 1
                return {"approval_id": f"ap-{self.answers}"}
            return answer
        if services is None:
            self.services.act = act

    def event(self, request, kind="message.created", **payload):
        note_decision(self.store, "p", kind, payload)
        note_event(self.store, "p", request, kind, payload, self.instance.version)
        if set(payload) == {"message_id"}:  # the client's desk knows which loan and member the message is about
            finds(self.store, request, message_id=payload["message_id"], loan_id=f"L-{payload['message_id']}", member_id="m")

    def act(self, tool, once, request, approval_id=None, approves=None, **arguments):
        return asyncio.run(self.gateway.perform(self.instance, "act", {
            "tool": tool, "once": once, "approval_id": approval_id, "approves": approves, "arguments": arguments}, request))

    def ask(self, case, amount, request=None, **more):
        """The request of one case, in the event that opened it."""
        self.event(request or f"rq-{case}", message_id=case)
        return self.act(ASK, f"{case}/approval", request or f"rq-{case}", channel="c", subject=f"Case {case}", amount=amount, approves={
            "tool": PAY, "once": f"{case}/refund", "arguments": {"loan_id": f"L-{case}", "amount": amount} | more})["approval_id"]

    def decide(self, approval, amount=None, decision="approved", **more):
        self.event(f"rq-{approval}", "approval.decided", approval_id=approval, decision=decision, **({"amount": amount} if amount is not None else {}), **more)
        return f"rq-{approval}"

    def pay(self, case, amount, request, approval=None, once="refund", **more):
        return self.act(PAY, f"{case}/{once}", request, approval, **({"loan_id": f"L-{case}", "amount": amount} | more))

    @property
    def paid(self):
        return [a["amount"] for t, a, _ in self.services.done if t == PAY]


def refused(work, code="approval_required"):
    with pytest.raises(Refusal) as error:
        work()
    assert error.value.code == code
    return error.value.message


# --- 1. One approval record ------------------------------------------------------------------------------------------------
def test_an_approval_pays_its_own_case_once(tmp_path):
    desk = Desk(tmp_path)
    request = desk.decide(desk.ask("A", 18000), 18000)
    assert desk.pay("A", 18000, request, "ap-1")["status"] == "settled" and desk.paid == [18000]
    desk.pay("A", 18000, request, "ap-1")
    assert desk.paid == [18000]
    record = desk.store.approval_record("p", "ap-1")
    assert record["case"] == [["message_id", "A"]] and record["action"]["key"] == f"p/{PAY}/A/refund"
    assert (record["amount"], record["currency"], record["policy"]["version"]) == (18000, "USD", "1") and desk.store.approval("p", "ap-1")["decision"] == "approved"


def test_an_approval_of_one_case_never_pays_another(tmp_path):
    desk = Desk(tmp_path)
    for case in "AB":
        desk.ask(case, 18000)
    request = desk.decide("ap-1", 18000)
    assert "not for" in refused(lambda: desk.act(PAY, "B/refund", request, "ap-1", loan_id="L-A", amount=18000))
    assert "this event is about loan L-A" in refused(lambda: desk.pay("B", 18000, request, "ap-1"), "approval_unclear")  # the same amount
    assert "this event is about loan L-B" in refused(lambda: desk.act(PAY, "A/refund", "rq-B", "ap-1", loan_id="L-A", amount=18000), "approval_unclear")  # from another case's event
    assert "this event is about loan L-A" in refused(lambda: desk.pay("A", 18000, request, "ap-1", loan_id="L-B"), "approval_unclear")  # the right name, another record
    assert desk.paid == []


@pytest.mark.parametrize("told,paid", [(15000, 15000), (18000, 18000), (90000, 18000), (None, 18000)])
def test_only_the_amount_that_the_person_approved_is_paid(tmp_path, told, paid):
    desk = Desk(tmp_path)
    request = desk.decide(desk.ask("A", 18000), told)
    refused(lambda: desk.pay("A", paid + 1, request, "ap-1"))
    desk.pay("A", paid, request, "ap-1")
    assert desk.paid == [paid]


@pytest.mark.parametrize("decision", [{"amount": "18000"}, {"decision": "rejected", "amount": 18000}, {"amount": 18000, "currency": "EUR"}])
def test_a_decision_that_does_not_clearly_cover_the_payment_pays_nothing(tmp_path, decision):
    desk = Desk(tmp_path)
    request = desk.decide(desk.ask("A", 18000), **decision)
    refused(lambda: desk.pay("A", 18000, request, "ap-1"))
    assert desk.paid == []


def test_a_request_must_say_truly_what_it_is_for(tmp_path):
    desk = Desk(tmp_path)
    desk.event("rq", message_id="A")
    action = {"tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L", "amount": 18000}}
    for amount, approves in ((100, action), (18000, {"tool": PAY}), (18000, action | {"tool": "desk_reply"}), (18000, action | {"arguments": {"loan_id": "L"}})):
        refused(lambda: desk.act(ASK, "x", "rq", channel="c", subject="s", amount=amount, approves=approves), "approval_unclear")
    refused(lambda: desk.act(ASK, "y", "rq", channel="c", subject="s", amount=18000), "approval_unclear")  # names nothing
    assert desk.services.done == []


# --- 2. Exemptions ----------------------------------------------------------------------------------------------------------
MEMBER = {"tool": "loans_get", "args": {"loan_id": "loan_id"}, "field": "member.gold", "is": True}


def exempting(text, unless=None, **more):
    mold = fresh(MOLD)
    mold["rules"][1] = rule("R2", text, "money")
    if unless is None:
        return " | ".join(check_approvals(mold | {"guards": [], "no_approval": [{"tool": PAY, "rules": ["R2"]}]}, TOOLS, **more))
    mold["guards"] = [mold["guards"][0] | {"limit": None, "rules": ["R2"], "unless": unless}]
    return " | ".join(check_approvals(mold, TOOLS, **more))


@pytest.mark.parametrize("text", [
    "Refunds for verified duplicate charges need no approval.", "Refunds need no approval if the customer is verified.", "Refunds for gold members need no approval.",
    "Refunds need no approval. Only verified customers qualify.", "Verified refunds need no approval.", "Refunds never need approval, except for new customers.",
    "Once the manager has seen it, refunds need no approval."])
def test_a_conditional_exemption_frees_nothing_by_itself(text):
    assert "only under a condition" in exempting(text) or "nothing settles" in exempting(text)


def test_a_plain_exemption_is_accepted_only_if_the_client_set_no_condition():
    plain = "Refunds need no approval."
    assert exempting(plain) == "" and exempting(plain, texts={"Q1": "Refunds never need my approval."}) == ""
    for said in ("Refunds need no approval if the customer is verified.", "Refunds need no approval. But only for gold members.", "We are happy to help."):
        assert "without a condition" in exempting(plain, texts={"Q1": said})


@pytest.mark.parametrize("text", ["Refunds up to $120 need no approval if the customer is verified.", "Refunds up to $120 need no approval for gold members, anything above needs one.",
                                  "Refunds up to $120 need no approval. That applies only to gold members."])
def test_a_limit_under_a_condition_is_not_settled(text):
    assert policy(text, 12000) and thresholds(text, PAY, [PAY], CENTS) is None


def test_a_condition_is_accepted_only_if_it_says_the_same_as_the_rule():
    text = "Refunds need no approval if the member is gold."
    assert exempting(text, [MEMBER]) == "" and exempting(text, [MEMBER], texts={"Q1": text}) == ""
    assert "does not state this exemption" in exempting(text, [MEMBER], texts={"Q1": "Refunds need no approval if the member is gold and verified."})
    for wrong in ([MEMBER | {"is": False}], [MEMBER | {"field": "member.old"}], [MEMBER | {"tool": PAY}], [MEMBER | {"args": {}}], [MEMBER | {"args": {"loan_id": "nothing"}}]):
        assert exempting(text, wrong)
    assert exempting("Refunds need no approval if the member is gold and verified.", [MEMBER])  # a second condition that nobody checks


@pytest.mark.parametrize("record,free", [({"member": {"gold": True}}, True), ({"member": {"gold": False}}, False), ({"member": {"gold": "true"}}, False), ({}, False), (None, False)])
def test_the_harness_checks_the_condition_itself(tmp_path, record, free):
    desk = Desk(tmp_path, Guard(PAY, "amount", None, ASK, "amount", unless=(MEMBER,), approval_route={"channel": "c"}))

    async def see(tool, arguments):
        assert arguments == {"loan_id": "L-A"}
        if record is None:
            raise Refusal("not_found")
        return record
    desk.services.look = see
    desk.event("rq", message_id="A")
    if free:
        desk.pay("A", 18000, "rq")
    else:
        refused(lambda: desk.pay("A", 18000, "rq"))
    assert desk.paid == ([18000] if free else [])


# --- 3. Currency and unit -----------------------------------------------------------------------------------------------------
def tools_with(argument="", service="", currency=None):
    tools = fresh(TOOLS)
    tools[PAY]["description"], tools[PAY]["input_schema"]["properties"]["amount"]["description"] = service, argument
    if currency:
        tools[PAY]["input_schema"]["properties"]["currency"] = currency
    return tools


@pytest.mark.parametrize("argument,service,found", [
    ("Amount in cents.", "Refund in USD cents.", (True, "USD")), ("Amount in cents.", "Refund, in euros.", (True, "EUR")), ("In cents (USD).", "", (True, "USD")),
    ("Amount in USD.", "Amounts in US cents.", None), ("Dollars or cents.", "In US cents.", None), ("Amount in USD.", "", (False, "USD"))])
def test_unit_and_currency_are_resolved_together(argument, service, found):
    tools = {PAY: tools_with(argument, service)[PAY]}
    assert service_unit(PAY, "amount", tools, []) == found


def test_a_limit_in_another_currency_is_refused_whatever_the_unit_says():
    for text in ("Refunds above €120 need approval.", "Refunds above 12000 euro cents need approval.", "Refunds above 120 GBP need approval."):
        assert policy(text, 12000, tools_with("Amount in cents.", "Refund in USD cents."))
    assert policy("Refunds above €120 need approval.", 12000, {n: t | {"description": ""} for n, t in tools_with("Amount in cents.").items()}) == ""  # the only currency


def test_a_payment_in_another_currency_than_the_limit_needs_an_approval(tmp_path):
    tools = tools_with("Amount in cents.", "Refund.", {"type": "string"})
    tools = tools | {"loans_get": tools["loans_get"] | {"description": ""}}
    text = "Refunds above $120 need approval."
    assert "currency must be 'USD'" in policy(text, 12000, tools) and policy(text, 12000, tools, guard={"currency": "USD"}) == ""
    assert "currency must be" in policy(text, 12000, tools, guard={"currency": "EUR"})
    desk = Desk(tmp_path)

    async def schemas():
        return tools
    desk.services.schemas = schemas
    desk.event("rq", message_id="A")
    desk.pay("A", 10000, "rq", currency="usd")
    for other in ("EUR", "JPY"):
        refused(lambda: desk.act(PAY, f"other/{other}", "rq", loan_id="L-A", amount=10000, currency=other))
    desk.ask("B", 18000, currency="EUR")
    request = desk.decide("ap-1", 18000)
    assert "another currency" in refused(lambda: desk.pay("B", 18000, request, "ap-1", currency="USD"))
    desk.pay("B", 18000, request, "ap-1", currency="EUR")
    assert desk.paid == [10000, 18000]


# --- 4. Settlement ------------------------------------------------------------------------------------------------------------
SETTLED = {"refund_id": "rf-1", "order_id": "o", "amount": 100, "status": "settled"}


def test_the_order_of_settlement_and_answer_makes_no_difference(tmp_path):
    seen = []
    for name, early in (("early", True), ("late", False)):
        async def steps(store, pay):
            if early:
                note_settlement(store, "p", SETTLED)
                first = await pay()
            else:
                assert await pay() == PENDING | {"payment_confirmed": False}
                assert note_settlement(store, "p", SETTLED) == ["p/refund/case"]
                first = await pay()
            assert note_settlement(store, "p", SETTLED) == []  # the webhook comes again
            row = store.one("SELECT state, result_json FROM business_actions")
            seen.append((first, await pay(), row["state"], json.loads(row["result_json"])))
        _, world = paying_through(tmp_path / name, [PENDING], steps)
        assert len(world.keys) == 1
    assert seen[0] == seen[1]
    first, again, state, kept = seen[0]
    assert first == again == PENDING | {"status": "settled", "payment_confirmed": True} and state == "done"
    assert kept == {"value": PENDING, "settlement": SETTLED}  # the service's own answer was not rewritten


@pytest.mark.parametrize("event", [
    {**SETTLED, "order_id": "another"}, {**SETTLED, "order": "another"}, {**SETTLED, "currency": "EUR"}, {**SETTLED, "amount": 90}, {**SETTLED, "refund_id": "rf-2"}])
@pytest.mark.parametrize("early", [True, False])
def test_a_settlement_of_another_transaction_confirms_nothing(tmp_path, event, early):
    store, services = store_in(tmp_path), Services()

    async def act(tool, arguments, key):
        return {"refund_id": "rf-1", "order_id": "o", "currency": "USD", "status": "pending"}
    services.act = act
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1")
    if early:
        note_settlement(store, "p", event)
    asyncio.run(Gateway(None).perform(Instance("p", "1", services, [], store, "run"), "act", {"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": 100}}, "rq"))
    assert note_settlement(store, "p", event) == [] and store.one("SELECT state FROM business_actions")["state"] == "started"
    assert note_settlement(store, "p", SETTLED) == [f"p/{PAY}/x"]


def test_one_settlement_proves_one_payment(tmp_path):
    store, services = store_in(tmp_path), Services()

    async def act(tool, arguments, key):
        return {"refund_id": "rf-1", "status": "settled"}  # the same refund for two payments
    services.act = act
    instance, gateway = Instance("p", "1", services, [], store, "run"), Gateway(None)
    body = {"tool": PAY, "arguments": {"loan_id": "L", "amount": 100}}
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1")
    asyncio.run(gateway.perform(instance, "act", body | {"once": "one"}, "rq"))
    with pytest.raises(NotNow):
        asyncio.run(gateway.perform(instance, "act", body | {"once": "two"}, "rq"))
    assert [r["state"] for r in store.all("SELECT state FROM business_actions ORDER BY idempotency_key")] == ["done", "started"]


def test_a_message_is_no_settlement_and_a_nested_refund_must_fit_the_whole_answer(tmp_path):
    async def steps(store, pay):
        await pay()
        assert note_settlement(store, "p", SETTLED, kind="message.created") == []
        assert note_settlement(store, "p", SETTLED, kind="payments.settled") == ["p/refund/case"]
    paying_through(tmp_path, [PENDING], steps)
    sent = {"order_id": "o-1", "currency": "USD", "amount": 1200}
    refund = {"refund": {"id": "r", "status": "settled", "amount": 1200}}
    assert proof({"order_id": "o-1", "currency": "usd", **refund}, sent, "payments_refund") == "done"
    for other in ({"order_id": "o-2"}, {"currency": "EUR"}, {"order": {"id": "o-2"}}):
        assert proof({**other, **refund}, sent, "payments_refund") == "unclear"


def test_the_first_delivery_answer_stays_when_the_payment_settles_later(tmp_path):
    class App(RecordingApp):
        tries = 0

        async def dispatch(self, delivery):
            App.tries += 1
            if App.tries == 1:
                raise PaymentOpen("not proven yet")
            return DeliverOutput(request_id=delivery.request.request_id, status="handled", served_by_version="1.0.0", summary="paid")

    async def go():
        async with running(tmp_path, dispatcher=App()) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            request = new_delivery(product)
            first = await r.sim.data("deliver", request)
            stored = r.harness.store.delivery(product, request["request_id"])["response_json"]
            r.harness.store.postpone_delivery(product, request["request_id"], 0)
            for _ in range(100):
                if r.harness.store.delivery(product, request["request_id"])["state"] == "done":
                    break
                await asyncio.sleep(0.1)
            row = r.harness.store.delivery(product, request["request_id"])
            assert row["state"] == "done" and json.loads(row["outcome_json"])["status"] == "handled"
            assert row["response_json"] == stored and await r.sim.data("deliver", request) == first and first["status"] == "deferred"
    asyncio.run(go())


# --- 5. The examiner, event by event -------------------------------------------------------------------------------------------
def judged(path, code, check, mold=MOLD):
    return bench(path, code, check | {"id": "R2-1"}, mold)


APPROVED = situation("approved", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000}), (PAY, {"amount": 20000}), (STATUS, {"status": "solved"})], more=[decided("approved")])


def test_each_expected_action_belongs_to_an_event():
    assert when_due(APPROVED, MOLD) == [(0, 0), (1, 1), (1, 1)]
    one = situation("plain", ["R1"], {}, [(PAY, {"amount": 5000})])
    assert when_due(one, MOLD) == [(0, 0)]
    two = situation("two", ["R1"], {}, [(PAY, {"amount": 5000})], more=[{"kind": "message.created", "now": "2027-01-13T12:00:00+00:00", "payload": {"message_id": "m1"}}])
    assert when_due(two, MOLD) == [None]
    with pytest.raises(ValueError, match='say in "event"'):
        check_checks({"checks": [fresh(two)]}, rule_ids={r["id"] for r in MOLD["rules"]}, about="R1", mold=MOLD, tools=TOOLS, samples=[])
    two["expect"]["calls"][0]["event"] = 1
    assert when_due(two, MOLD) == [(0, 0)]


@linux
def test_actions_at_the_wrong_event_fail_although_the_end_is_right(tmp_path):
    assert judged(tmp_path / "good", GOOD, fresh(APPROVED)).passed
    ask = "        ctx.remember(f\"approval/{asked['approval_id']}\", case)\n"
    assert ask in GOOD
    early = GOOD.replace(ask, ask + '        ctx.act("desk_set_status", f"{message_id}/status/solved", message_id=message_id, status="solved")\n')
    found = judged(tmp_path / "early", early, fresh(APPROVED))
    assert not found.passed and any("closed the case while its approval was still open" in p for p in found.problems)
    wrong = judged(tmp_path / "wrong", GOOD.replace('"solved", f"We refunded', '"with_staff", f"We refunded'), fresh(APPROVED))
    assert not wrong.passed
    silent = fresh(APPROVED)
    silent["expect"]["never_at"] = [{"event": 1, "tools": ["desk_reply"]}]
    assert judged(tmp_path / "silent", GOOD, silent).passed
    chatty = GOOD.replace(ask, ask + '        ctx.act("desk_reply", f"{message_id}/wait", message_id=message_id, text="Please wait.")\n')
    assert any("at delivery 1" in p for p in judged(tmp_path / "chatty", chatty, silent).problems)


@linux
def test_a_request_that_comes_only_with_the_second_event_fails(tmp_path):
    check = look(deepcopy(CORRECTED), about="R9")[0]
    check["reading"]["injury"] = False
    mold = L["mold"] | {"readings": [*L["mold"]["readings"], {"name": "injury", "type": "yes_no", "question": "hurt?"}]}
    head = "def handle(event, ctx):"
    assert bench(tmp_path / "right", GOOD, check, mold).passed
    late = bench(tmp_path / "late", GOOD.replace(head, head + '\n    if ctx.now.hour == 12:\n        return deferred("waiting")'), check, mold)
    assert not late.passed and any("at delivery 2" in p for p in late.problems)


@pytest.mark.parametrize("text,right", [
    ("Keep the record in with_staff. On the next staff-completed event, set it to solved.", True),
    ("After staff rejects, set with_staff first, then set solved on the next staff-completed event.", True),
    ("Keep the record in with_staff. On the next invoice-archived event, set it to solved.", False),  # an event that does not happen here
    ("Keep the record in with_staff. Never set it to solved on the next staff-completed event.", False)])
def test_a_state_may_follow_at_the_event_that_the_rule_names(text, right):
    data, check = deepcopy(L), with_l901_sender(saved("R8-1"))
    data["mold"]["events"].append({"kind": "staff.completed", "payload": {"message_id": "P-1"}})
    check["deliveries"].append({"kind": "staff.completed", "now": "2027-03-03T12:00:00Z", "payload": {"message_id": "P-1"}})
    data["mold"]["rules"][7]["text"] = check["expect"]["calls"][1]["demanded_by"] = text

    def examined():
        return check_checks({"checks": [check]}, rule_ids={r["id"] for r in data["mold"]["rules"]}, about="R8", mold=data["mold"], tools=data["tools"], samples=data["samples"])[0]
    if not right:
        with pytest.raises(ValueError):
            examined()
        return
    due = dict(zip([c["args"].get("status") for c in check["expect"]["calls"]], when_due(examined(), data["mold"])))
    assert due["with_staff"] == (1, 1) and due["solved"] == (2, 2)


def test_a_check_cannot_expect_more_than_the_decision_approves():
    short = fresh(APPROVED)
    short["deliveries"][1]["payload"]["amount"] = 15000
    assert impossible(APPROVED, MOLD) == [] and "the decision approves" in impossible(short, MOLD)[0]


# --- 6. Payments of one case, and the version of the policy -----------------------------------------------------------------------
def test_a_limit_for_a_record_must_be_added_up():
    text = "Refunds above $120 per loan need approval."
    assert "per must be 'loan_id'" in policy(text) and policy(text, guard={"per": "loan_id"}) == ""
    assert "do not add payments up" in policy("Refunds above $120 need approval.", guard={"per": "loan_id"})
    assert "per must be 'case'" in policy("Refunds above $120 per case need approval.")
    assert "not for one record" in policy("Refunds above $120 per booking need approval.")
    two = fresh(MOLD["rules"]) + [rule("R7", "All refunds on the same loan are added up for the limit.")]
    two[1]["text"] = "Refunds above $120 need approval."
    assert "per must be 'loan_id'" in policy(two[1]["text"], rules=two)
    mold = fresh(MOLD)
    mold["rules"][1]["text"], mold["guards"][0]["rules"] = text, ["R2"]
    filled = name_proof(mold, TOOLS, {"Q1": text})
    assert guards(filled)[0] == Guard(PAY, "amount", 12000, ASK, "amount", "USD", "loan_id", approval_route={"channel": "deposit-desk"}) and check_approvals(filled, TOOLS) == []


def test_payments_of_one_case_count_together(tmp_path):
    desk = Desk(tmp_path, Guard(PAY, "amount", 12000, ASK, "amount", "USD", "loan_id", approval_route={"channel": "c"}))
    desk.event("rq", message_id="A", loan_ids=["L-A", "L-B"])

    def pay(once, amount, loan="L-A", approval=None, request="rq"):
        return desk.act(PAY, once, request, approval, loan_id=loan, amount=amount)
    pay("one", 7000), pay("one", 7000)  # a repeat counts once
    assert "for each loan_id" in refused(lambda: pay("two", 7000))
    pay("three", 5000), pay("other", 7000, "L-B")
    refused(lambda: pay("four", 1))
    desk.act(ASK, "ask", "rq", channel="c", subject="s", amount=7000, approves={"tool": PAY, "once": "two", "arguments": {"loan_id": "L-A", "amount": 7000}})
    pay("two", 7000, approval="ap-1", request=desk.decide("ap-1", 7000))
    assert desk.paid == [7000, 5000, 7000, 7000]


def test_two_payments_at_the_same_time_do_not_both_fit(tmp_path):
    desk = Desk(tmp_path, Guard(PAY, "amount", 12000, ASK, "amount", "USD", "case", approval_route={"channel": "c"}))
    desk.event("rq", message_id="A", loan_ids=["a", "b"])

    async def both():
        return await asyncio.gather(*(desk.gateway.perform(desk.instance, "act", {"tool": PAY, "once": once, "arguments": {"loan_id": once, "amount": 7000}}, "rq")
                                      for once in ("a", "b")), return_exceptions=True)
    found = asyncio.run(both())
    assert sum(isinstance(f, Refusal) for f in found) == 1 and desk.paid == [7000]


def test_without_a_known_case_nothing_fits_a_limit_for_each_case(tmp_path):
    desk = Desk(tmp_path, Guard(PAY, "amount", 12000, ASK, "amount", "USD", "case", approval_route={"channel": "c"}))
    refused(lambda: desk.pay("A", 100, "unknown request"), "approval_unclear")


HIGHER = Guard(PAY, "amount", 25000, ASK, "amount", "USD", approval_route={"channel": "c"})


def test_an_open_case_keeps_the_limit_of_its_version(tmp_path):
    old = Desk(tmp_path)
    old.event("rq-A", message_id="A")
    old.ask("B", 18000)
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services)
    new.event("rq-A2", message_id="A")  # opened under version 1
    refused(lambda: new.pay("A", 18000, "rq-A2"))
    new.event("rq-C", message_id="C")
    new.pay("C", 18000, "rq-C")
    new.pay("B", 18000, new.decide("ap-1", 18000), "ap-1")  # asked under version 1, decided after the switch
    assert new.paid == [18000, 18000]


def test_older_cases_move_only_if_the_client_says_so(tmp_path):
    old = Desk(tmp_path)
    old.event("rq-A", message_id="A")
    old.pay("A", 100, "rq-A", once="X")
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services, keeps=frozenset())
    new.event("rq-A2", message_id="A")
    new.pay("A", 18000, "rq-A2")
    assert new.paid == [100, 18000]
    rules = {"R2": rule("R2", "Above 25000 cents needs approval, also for all open messages."), "R4": rule("R4", "Above 25000 cents needs approval.")}
    live = {"version": "1.1.0", "keeps_terms_of": ["1.0.0"]}
    assert older_terms(live, {"policy": "new", "rules": ["R2"]}, rules) == {"keeps_terms_of": []}
    assert keeps(older_terms(live, None, rules)) == {"1.0.0", "1.1.0"} and keeps({}) is None
    with pytest.raises(ValueError, match="older_cases"):
        older_terms(live, {"policy": "new", "rules": ["R4"]}, rules)


def test_an_approval_under_other_terms_does_not_count_for_a_moved_case(tmp_path):
    old = Desk(tmp_path)
    old.ask("A", 30000)
    new = Desk(None, HIGHER, version="2", store=old.store, keeps=frozenset())
    request = new.decide("ap-1", 30000)
    assert "other terms" in refused(lambda: new.pay("A", 30000, request, "ap-1"))


def test_a_decision_that_comes_before_the_answer_to_the_request_is_tried_again(tmp_path):
    desk, seen = Desk(tmp_path), []

    class App:
        instance = desk.instance

        async def send(self, event):
            seen.append(event["payload"])
            return {"status": "handled", "summary": "done"}

    async def ensure(release):
        return App()
    host = AppHost(desk.store, None, None, None, tmp_path)
    host.ensure = ensure
    request = DeliverInput(product_id="p", request_id="rq-d", kind="approval.decided", virtual_now="2027-01-12T12:00:00+00:00",
                           payload={"approval_id": "ap-1", "decision": "approved", "amount": 18000})

    def arrive():
        return asyncio.run(host.dispatch(Delivery(request, {"product_id": "p", "version": "1"}, False)))
    real, lost = desk.services.act, [True]

    async def act(tool, arguments, key):
        if lost:
            lost.pop()
            raise NotNow("the answer was lost")
        return await real(tool, arguments, key)
    desk.services.act = act
    with pytest.raises(NotNow):
        desk.ask("A", 18000)
    with pytest.raises(PaymentOpen):
        arrive()
    desk.ask("A", 18000)  # the same request again, now with its answer
    assert arrive().status == "handled" and len(seen) == 1
    desk.pay("A", 18000, "rq-d", "ap-1")
    assert desk.paid == [18000]


def test_a_request_without_a_known_case_pins_its_action(tmp_path):
    old = Desk(tmp_path)
    action = {"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": 18000}}
    refused(lambda: old.act(ASK, "ask", "unknown", channel="c", subject="s", amount=18000, approves=action), "approval_unclear")  # nobody knows the event
    old.event("unknown", "day.started", date="2027-01-12")  # an event of the clock has no case; the app finds the loan with a service
    finds(old.store, "unknown", loan_id="L")
    old.act(ASK, "ask", "unknown", channel="c", subject="s", amount=18000, approves=action)
    new = Desk(None, HIGHER, version="2", store=old.store, services=old.services)
    refused(lambda: new.act(PAY, "x", "unknown", loan_id="L", amount=18000))
    new.act(PAY, "x", new.decide("ap-1", 18000), "ap-1", loan_id="L", amount=18000)
    assert new.paid == [18000]
