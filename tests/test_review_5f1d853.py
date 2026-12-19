"""Regressions for the five blockers that the independent review found in commit 5f1d853."""

import asyncio
import json
from pathlib import Path

import pytest
from support import RecordingApp, make_live, new_delivery, new_order, running
from test_pipeline import ASK, GOOD, MOLD, PAY, STATUS, TOOLS, Services, decided, fresh, linux, rule, situation, store_in
from test_review_2598bf8 import checked
from test_shared_improvements import MOLD as L_MOLD
from test_shared_improvements import SAVED, EnvelopeWorld, Talk, desk, envelope, look, through, with_l901_sender

from harness.apps import AppFailed, AppHost, PaymentOpen
from harness.approvals import hold, name_proof, thresholds
from harness.checks import Bench, pretended_approval
from harness.consent import note_event, snapshot
from harness.contracts import DeliverInput
from harness.discovery import TOPICS, reply_text, unanswered, usable
from harness.gateway import Gateway, Instance, NotNow, Refusal
from harness.mold import Guard, check_approvals, check_mold
from harness.payments import makes_payment, moves_money, note_settlement, proof
from harness.pipeline import SKELETON
from harness.service import Delivery

CREDIT = {"description": "Store credit, in US cents.", "read_only": None, "output_schema": None, "input_schema": {
    "type": "object", "properties": {"amount": {"type": "integer"}, "idempotency_key": {"type": "string"}}, "required": ["amount", "idempotency_key"]}}
CENTS = (True, "USD")


# --- 1. Approval -------------------------------------------------------------------------------------------------------------------
def policy(text, limit=12000, tools=TOOLS, texts=None, source=None, **changes):
    mold = fresh(MOLD)
    mold["rules"][1] = rule("R2", text, "money", source)
    mold["guards"] = [mold["guards"][0] | {"limit": limit, "rules": ["R2"]} | changes.pop("guard", {})]
    return " | ".join(check_approvals(mold | changes, tools, texts))


@pytest.mark.parametrize("text,limit", [
    ("Refunds above 12000 cents need approval.", 12000), ("Refunds above $120 need approval.", 12000), ("Refunds above $1,200 need approval.", 120000),
    ("Refunds of $120 or more need approval.", 11999), ("Never refund more than $120 without approval.", 12000),
    ("Refunds up to $50 need no approval, anything above waits for approval.", 5000),
    ("Any refund above 12000 cents, so above $120, needs my yes first. Exactly $120 does not.", 12000),
    ("I only approve refunds above 15000 cents instead of 12000.", 15000)])
def test_a_limit_that_the_rule_states_is_accepted_in_the_unit_of_the_service(text, limit):
    assert policy(text, limit) == ""


@pytest.mark.parametrize("text,limit", [
    ("Refunds above 12000 cents need approval.", 1200000),  # cents taken for dollars: a hundred times too much
    ("Refunds above $120 need approval.", 120),  # dollars taken for cents
    ("Refunds above 12000 need approval.", 12000),  # no unit
    ("Refunds above 120 euros need approval.", 12000),  # another currency
    ("After 30 days, refunds above 12000 cents need approval.", 30),  # a number that is no limit
    ("Refunds above 12000 cents need no approval.", 12000),  # the other way round
    ("Refunds below 12000 cents need approval.", 12000),
    ("Refunds above 12000 cents need approval by Ana, above 50000 cents approval by the owner.", 50000),  # not the lowest
    ("Credits above 12000 cents need approval.", 12000),  # another payment
    ("A fee of 12000 cents is added. Refunds need approval.", 12000),
    ("Refunds above 12000 cents never need approval.", 12000),
    ("Refunds above 12000 cents a week need approval.", 12000),  # adds payments up, which a limit per payment cannot keep
    ("Refunds above 12000 cents per customer need approval.", 12000),
    ("Every refund needs approval. Limits above 12000 cents need a second approval.", 12000),
    ("Refunds above 12000 cents need approval, and every refund to a new card needs approval.", 12000)])
def test_a_limit_with_the_wrong_unit_amount_or_action_is_refused(text, limit):
    assert "no confirmed rule" in policy(text, limit) or "another payment" in policy(text, limit)


@pytest.mark.parametrize("name,description,argument,money", [
    ("payments_refund_order", "Refund the whole order.", "order_id", True), ("wallet_topup", "", "value", True), ("giftcard_issue", "", "sum", True),
    ("orders_cancel", "Cancel an order. The customer gets the money back.", "order_id", True), ("billing_waive_fee", "", "fee_id", True),
    ("inventory_reserve", "", "quantity", False), ("desk_reply", "Reply, for example about a refund.", "text", False),
    ("chat_request_approval", "Ask for approval of a payment.", "amount", False)])
def test_services_that_move_money_are_found_without_an_amount_too(name, description, argument, money):
    tool = {"description": description, "input_schema": {"properties": {argument: {}, "idempotency_key": {}}}}
    assert moves_money(name, tool) is money
    assert makes_payment("shop_update_price", {"input_schema": {"properties": {"price_cents": {}, "idempotency_key": {}}}}) is False  # writes it down
    assert makes_payment(name, tool) is (name in ("payments_refund_order", "wallet_topup", "giftcard_issue"))  # a cancelled order answers "cancelled"


def test_the_unit_must_come_from_the_service_or_the_client():
    silent = fresh(TOOLS)
    for tool in silent.values():
        tool["description"] = ""
    text = "Refunds above 12000 cents need approval."
    assert "in which unit" in policy(text, tools=silent)
    told = fresh(MOLD["rules"])
    told[0]["text"] = "All amounts are in US cents."
    told[1]["text"] = text
    assert policy(text, tools=silent, rules=told) == ""
    dollars = fresh(TOOLS)
    dollars[PAY]["description"], dollars[ASK]["description"] = "Pays back, in US dollars.", "Asks. Amount in US dollars."
    assert policy(text, 120, dollars) == "" and "no confirmed rule" in policy(text, 12000, dollars)
    dollars[ASK]["description"] = "Asks. Amount in US cents."
    assert policy(text, 120, dollars) == ""  # the harness converts the amount of the request
    dollars[ASK]["description"] = "Asks. Amount in euro cents."
    assert "another currency" in policy(text, 120, dollars)
    dollars[ASK]["description"] = "Asks. Amount in USD."
    assert "in which unit chat_request_approval" in policy(text, 120, dollars)


def test_every_payment_needs_a_decision_whatever_words_the_rules_use():
    for text in ("Refunds above 12000 cents are only made after Ana has seen them.", "Pay the deposit back."):  # no word for "approval"
        assert "nothing settles whether it needs an approval" in policy(text, guards=[])
    other = policy("Refunds above 12000 cents need approval.", guards=[{"tool": "desk_reply", "amount_field": None, "limit": None, "approval_tool": ASK,
                                                                         "approval_amount_field": None, "rules": ["R2"]}])
    assert f"{PAY} moves money" in other  # a guard for another service protects no payment
    two = TOOLS | {"shop_credit": CREDIT}
    assert "shop_credit moves money" in policy("Refunds above 12000 cents need approval.", tools=two)
    free = fresh(MOLD["rules"]) + [rule("R7", "Store credits need no approval.")]
    free[1]["text"] = "Refunds above 12000 cents need approval."
    exempt = {"no_approval": [{"tool": "shop_credit", "rules": ["R7"]}]}
    assert policy(free[1]["text"], tools=two, rules=free, **exempt) == ""
    for text, source in (("Store credits are given gladly.", None), ("Store credits up to 5000 cents need no approval.", None),
                         ("Store credits need no approval.", {"type": "default", "ref": "", "reason": "guess"})):
        assert "shop_credit moves money" in policy(free[1]["text"], tools=two, rules=[*free[:-1], rule("R7", text, source=source)], **exempt)


def test_the_source_of_a_rule_must_state_its_limit():
    text = "Refunds above 12000 cents need approval."
    assert policy(text, texts={"Q1": "Any refund above $120 needs my yes."}) == ""
    for said in ("We are happy to help.", "Any refund above $150 needs my yes.", "Any credit above $120 needs my yes."):
        assert "does not state the limit" in policy(text, texts={"Q1": said, "Q12": "Any refund above $120 needs my yes."})


def test_a_wrong_answer_number_is_corrected_only_if_the_client_really_said_it():
    mold = fresh(MOLD)
    mold["guards"][0]["rules"] = ["R2"]
    texts = {"Q1": "Hello.", "Q4": "Any refund above $120 needs my yes."}
    assert name_proof(mold, TOOLS, texts)["rules"][1]["source"]["ref"] == "Q4" and mold["rules"][1]["source"]["ref"] == "Q1"
    for texts in ({"Q1": "Hello."}, texts | {"Q5": "Any refund above $150 needs my yes."}):  # nobody said it, or two people disagree
        same = name_proof(mold, TOOLS, texts)
        assert same["rules"][1]["source"]["ref"] == "Q1" and check_approvals(same, TOOLS, texts)


@pytest.mark.parametrize("change", [{"guards": []}, {"guards": [MOLD["guards"][0] | {"limit": 1200000, "rules": ["R2"]}]},
                                    {"guards": [MOLD["guards"][0] | {"tool": "desk_reply", "amount_field": None, "limit": None, "rules": ["R2"]}]}])
def test_what_is_not_settled_is_held(change, tmp_path):
    held = hold(fresh(MOLD) | change, TOOLS)
    assert check_mold(fresh(held), TOOLS, 1, set())
    guard = next(g for g in held["guards"] if g["tool"] == PAY)
    assert guard["limit"] is None and guard["approval_tool"] == ASK and any(PAY in p for p in held["open_points"])
    services = Services()
    instance = Instance("p", "1", services, [Guard(PAY, guard["amount_field"], guard["limit"], ASK, guard["approval_amount_field"], approval_route={"channel": "c"})], store_in(tmp_path), "run")
    note_event(instance.store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1")
    with pytest.raises(Refusal) as error:
        asyncio.run(Gateway(None).perform(instance, "act", {"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": 1}}, "rq"))
    assert error.value.code == "approval_required" and services.done == []


def test_two_limits_in_one_sentence_belong_to_their_own_payment():
    text = "Refunds above $100 and credits above $500 need approval."
    both = [PAY, "shop_credit"]
    assert {a for a, _ in thresholds(text, PAY, both, CENTS)} == {10000} and {a for a, _ in thresholds(text, "shop_credit", both, CENTS)} == {50000}


# --- 2. Payment confirmation ---------------------------------------------------------------------------------------------------------
SENT = {"loan_id": "L", "amount": 100}


@pytest.mark.parametrize("answer,shown", [
    # the three reproductions of the review
    ({"order_id": "o-1", "status": "completed"}, "unclear"), ({"order": {"id": "o-1", "status": "completed"}}, "unclear"),
    ({"ok": True, "message": "Request received"}, "unclear"), ({"status": "success", "message": "Request received"}, "unclear"), ({"ticket_id": "t-9", "amount": 100}, "unclear"),
    ({"ticket_id": "t-9", "amount": 100, "status": "completed"}, "unclear"),
    # this refund, and a final status that belongs to it
    ({"refund_id": "r", "status": "settled"}, "done"), ({"refund_id": "r", "order_id": "o", "amount": 100, "status": "settled"}, "done"),
    ({"refund": {"id": "r", "status": "Completed"}}, "done"), ({"data": {"refund_id": "r", "refund_status": "completed", "order_id": "o"}}, "done"),
    ({"object": "refund", "id": "r", "status": "succeeded"}, "done"), ({"refund_id": 7, "settled": True, "status": "settled"}, "done"),
    # this refund, but not shown as completed
    ({"refund_id": "r", "status": "pending"}, "pending"), ({"refund_id": "r", "amount": 100, "state": "in progress"}, "pending"), ({"refund_id": "r", "amount": 100}, "pending"),
    ({"refund_id": "r", "status": "success"}, "pending"), ({"refund_id": "r", "status": "settled", "settled": False}, "pending"),
    ({"refund_id": "r", "order_id": "o", "status": "completed"}, "pending"),  # perhaps the order is completed
    ({"refund_id": "r", "status": "settled", "message": "will be paid out later"}, "pending"),
    # nothing about this refund
    ({"status": "settled"}, "unclear"), ({"paid": True}, "unclear"), ({"ok": True}, "unclear"), ({"amount": 100, "status": "paid"}, "unclear"),
    ({"payment_id": "p", "status": "settled"}, "unclear"),  # the customer's own payment, which the refund gives back
    ({"refund_request_id": "q", "status": "completed"}, "unclear"), ({"confirmation_number": "c", "status": "completed"}, "unclear"),
    ({"order": {"id": "o", "refund": {"id": "old", "status": "settled"}}}, "unclear"), ({"refunds": [{"refund_id": "old", "status": "settled"}]}, "unclear"),
    ({"refund_id": "L", "status": "settled"}, "unclear"),  # only what the caller sent
    ({"refund_id": "r", "status": "settled", "amount": 90}, "unclear"), ({"refund_id": "r", "status": "settled", "loan_id": "another"}, "unclear"),
    ({"refund_id": "r", "status": "banana"}, "unclear"), ({"refund_id": "r"}, "unclear"), ({"refund_id": "", "status": "settled"}, "unclear"),
    ({"refund_id": "r", "status": "settled", "error": "x"}, "unclear"), ({"message": "received"}, "unclear"), ("ok", "unclear"), ({"a": 1}, "unclear"),
    # refused
    ({"status": "declined"}, "refused"), ({"refund_id": "r", "status": "failed"}, "refused"), ({"order_id": "o", "status": "cancelled"}, "unclear")])
def test_only_evidence_of_this_payment_and_its_final_status_proves_it(answer, shown):
    assert proof(answer, SENT, PAY) == shown


@pytest.mark.parametrize("tool,answer,shown", [
    ("payments_credit", {"credit_id": "c", "status": "settled"}, "done"), ("payments_credit", {"refund_id": "r", "status": "settled"}, "unclear"),
    ("payments_refund", {"payment_id": "p", "status": "settled"}, "unclear"), ("billing_pay", {"payment_id": "p", "status": "paid"}, "done"),
    ("desk_compensate", {"payment_id": "p", "status": "paid"}, "done"), ("desk_compensate", {"ticket_id": "t", "status": "completed"}, "unclear")])
def test_the_proof_belongs_to_the_kind_of_payment_that_the_tool_makes(tool, answer, shown):
    assert proof(answer, SENT, tool) == shown


def state(store):
    return store.one("SELECT state FROM business_actions")["state"]


def paying_through(tmp_path, answers, steps):
    store, world = store_in(tmp_path), EnvelopeWorld(*map(envelope, answers))
    note_event(store, "p", "rq", "message.created", {"message_id": "M-1"}, "1")

    async def work(live):
        gateway, instance = Gateway(None), Instance("p", "1", live, [], store, "run")
        await steps(store, lambda request="rq": gateway.perform(instance, "act", {"tool": "refund", "once": "case", "arguments": {}}, request))
    through(world, work)
    assert set(world.keys) == {"p/refund/case"}
    return store, world


PENDING = {"refund_id": "rf-1", "status": "pending"}


@pytest.mark.parametrize("unknown", [
    {"order_id": "o-1", "status": "completed"}, {"ok": True, "message": "Request received"}, {"ticket_id": "t-9", "amount": 100},  # the review's three
    {"status": "banana"}, {"message": "received"}, {"status": "pending"}, {"refund_id": "rf-1"}, {"status": "settled"}])
def test_an_unrecognised_answer_stays_open_and_is_asked_again_with_the_same_key(tmp_path, unknown):
    async def steps(store, pay):
        with pytest.raises(NotNow):
            await pay()
        assert state(store) == "started"
        assert (await pay())["status"] == "settled" and state(store) == "done"
    _, world = paying_through(tmp_path, [unknown, {"refund_id": "rf-1", "status": "settled"}], steps)
    assert len(world.keys) == 2


def test_a_pending_payment_is_not_recorded_as_done_and_is_confirmed_by_the_same_key(tmp_path):
    async def steps(store, pay):
        for _ in range(2):
            assert await pay() == PENDING | {"payment_confirmed": False} and state(store) == "started"
        assert await pay() == {"refund_id": "rf-1", "status": "settled"} and state(store) == "done"
        await pay()  # nothing more is sent
    store, world = paying_through(tmp_path, [PENDING, PENDING, {"refund_id": "rf-1", "status": "settled"}], steps)
    assert len(world.keys) == 3 and [r["outcome"] for r in store.all("SELECT outcome FROM service_calls")] == ["pending", "repeated", "repeated", "repeated"]


def test_the_official_settlement_event_confirms_the_payment(tmp_path):
    settled = {"refund_id": "rf-1", "order_id": "o", "amount": 100, "status": "settled"}

    async def steps(store, pay):
        await pay()
        for wrong in ({**settled, "refund_id": "rf-2"}, {**settled, "status": "failed"}, {"refund_id": "rf-1"}, {**settled, "status": "completed"},
                      {"order_id": "o", "status": "completed"}, {"ticket_id": "rf-1", "status": "settled"}):
            assert note_settlement(store, "p", wrong) == [] and state(store) == "started"
        assert note_settlement(store, "p", settled) == ["p/refund/case"] and state(store) == "done"
        assert (await pay())["payment_confirmed"] is True
    _, world = paying_through(tmp_path, [PENDING], steps)
    assert len(world.keys) == 1


def test_a_settlement_that_arrives_before_the_answer_is_not_lost(tmp_path):
    async def steps(store, pay):
        assert note_settlement(store, "p", {"refund_id": "rf-1", "status": "settled"}) == []
        await pay()
        assert state(store) == "done"
    paying_through(tmp_path, [PENDING], steps)


def test_a_settlement_of_another_amount_confirms_nothing(tmp_path):
    store, services = store_in(tmp_path), Services()

    async def act(tool, arguments, key):
        return {"refund_id": "rf-1", "status": "pending"}
    services.act = act
    instance = Instance("p", "1", services, [], store, "run")
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1")
    asyncio.run(Gateway(None).perform(instance, "act", {"tool": PAY, "once": "x", "arguments": SENT}, "rq"))
    assert note_settlement(store, "p", {"refund_id": "rf-1", "amount": 90, "status": "settled"}) == [] and state(store) == "started"


def test_an_event_that_runs_again_does_not_mistake_its_own_payment_for_an_old_one(tmp_path):
    """The service paid, but its answer proved nothing. The record shows the payment now; the same request must still ask about it."""
    store, services = store_in(tmp_path), Services()
    paid, answers = [], [{"message": "received"}, {"refund_id": "rf-1", "status": "settled"}]

    async def see(tool, arguments):
        return {"refunded": sum(paid)}

    async def act(tool, arguments, key):
        if not paid:
            paid.append(arguments["amount"])
        return answers.pop(0)
    services.look, services.act = see, act
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1")
    gateway, instance = Gateway(None), Instance("p", "1", services, [], store, "run")

    def look_up(request):
        return asyncio.run(gateway.perform(instance, "look", {"tool": "loans_get", "arguments": {"loan_id": "L"}}, request))
    assert look_up("rq") == {"refunded": 0}
    with pytest.raises(NotNow):
        asyncio.run(gateway.perform(instance, "act", {"tool": PAY, "once": "x", "arguments": SENT}, "rq"))
    assert look_up("rq") == {"refunded": 0} and look_up("another event") == {"refunded": 100}


def test_a_held_cancellation_is_confirmed_by_its_own_answer(tmp_path):
    """Cancelling can give money back, so it may need an approval. "cancelled" is then its success, not a refused payment."""
    store, services = store_in(tmp_path), Services()

    async def act(tool, arguments, key):
        return {"order_id": "o-1", "status": "cancelled"}

    async def schemas():
        return TOOLS | {"orders_cancel": {"description": "", "read_only": None, "output_schema": None, "input_schema": {
            "type": "object", "properties": {"order_id": {"type": "string"}, "idempotency_key": {"type": "string"}}}}}
    services.act, services.schemas = act, schemas
    guard = Guard("orders_cancel", None, None, ASK, None)
    store.add_approval("p", "ap-1", "run", {}, {"case": [], "policy": {"version": "1", "guard": snapshot(guard)}, "amount": None, "currency": None, "action": {
        "tool": "orders_cancel", "key": "p/orders_cancel/x", "arguments": {"order_id": "o-1"}}})
    store.decide_approval("p", "ap-1", "approved", {})
    # Exercise payment confirmation from a supported case event.
    note_event(store, "p", "rq", "message.created", {"message_id": "M-1", "order_id": "o-1"}, "1")
    instance = Instance("p", "1", services, [guard], store, "run")
    body = {"tool": "orders_cancel", "once": "x", "arguments": {"order_id": "o-1"}, "approval_id": "ap-1"}
    assert asyncio.run(Gateway(None).perform(instance, "act", body, "rq"))["status"] == "cancelled" and state(store) == "done"


def test_an_app_cannot_write_the_harness_own_notes(tmp_path):
    instance = Instance("p", "1", Services(), [], store_in(tmp_path), "run")
    with pytest.raises(Refusal, match="reserved_name"):
        asyncio.run(Gateway(None).perform(instance, "remember", {"key": "_settled/rf-1", "value": {"status": "settled"}}, "rq"))


@pytest.mark.parametrize("error,state_after", [(PaymentOpen("unproven"), "processing"), (AppFailed("a bug"), "failed")])
def test_an_unproven_payment_is_never_given_up(tmp_path, monkeypatch, error, state_after):
    monkeypatch.setattr("harness.service.MAX_ATTEMPTS", 1)

    class App(RecordingApp):
        async def dispatch(self, delivery):
            raise error

    async def go():
        async with running(tmp_path, dispatcher=App()) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            request = new_delivery(product)
            assert (await r.sim.data("deliver", request))["status"] == "deferred"
            return r.harness.store.delivery(product, request["request_id"])["state"]
    assert asyncio.run(go()) == state_after


@pytest.mark.parametrize("sent", [True, False])
def test_the_dispatcher_tells_an_unproven_payment_from_another_failure(tmp_path, sent):
    store, services = store_in(tmp_path), Services()
    instance = Instance("p", "1", services, [], store, "run")

    async def act(tool, arguments, key):
        return {"message": "received"}
    services.act = act

    class App:
        async def send(self, event):
            if sent:
                try:
                    await Gateway(None).perform(instance, "act", {"tool": PAY, "once": "x", "arguments": SENT}, event["request_id"])
                except NotNow as error:
                    raise AppFailed(str(error)) from None
            raise AppFailed("a bug")
    app = App()
    app.instance = instance
    host = object.__new__(AppHost)
    host.store, host._busy = store, {}

    async def ensure(_):
        return app
    host.ensure = ensure
    request = DeliverInput(product_id="p", request_id="rq", kind="message.created", virtual_now="2027-01-12T12:00:00+00:00", payload={"loan_id": "L"})
    with pytest.raises(AppFailed) as error:
        asyncio.run(host.dispatch(Delivery(request, {"product_id": "p", "version": "1"}, False)))
    assert isinstance(error.value, PaymentOpen) is sent


# --- 3. Rehearsal L -------------------------------------------------------------------------------------------------------------------------
_ARCHIVED_R9 = json.loads((Path(__file__).parent / "fixtures" / "rehearsal_l_corrections.json").read_text(encoding="utf-8").replace("deposit-approvals", "deposit-desk"))["checks"]["R9-1"]
CORRECTED = with_l901_sender(_ARCHIVED_R9)


def test_the_corrected_r9_1_asks_first_and_then_waits():
    with pytest.raises(ValueError, match="no approval was requested in this check"):
        look(fresh(SAVED["R9-1"]), about="R9")
    check = look(fresh(CORRECTED), about="R9")[0]
    assert [c["tool"] for c in check["expect"]["calls"]] == [ASK] and len(check["deliveries"]) == 2
    assert {PAY, "desk_reply", STATUS} <= set(check["expect"]["never"]) and SAVED["R9-1"]["world"][0]["result"]["status"] == "waiting_on_approval"
    assert pretended_approval(fresh(SAVED["R9-1"]), L_MOLD | {"guards": []}) == []


# --- 4. Examiner -----------------------------------------------------------------------------------------------------------------------------
def bench(tmp_path, logic, check, mold=MOLD, way="plain"):
    (tmp_path / "app").mkdir(parents=True)
    for name in ("__init__.py", "kit.py", "server.py"):
        (tmp_path / "app" / name).write_text((SKELETON / "app" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "app" / "logic.py").write_text(logic, encoding="utf-8")

    async def go():
        gateway = Gateway(None)
        async with gateway.serving(), Bench(tmp_path, gateway, mold, TOOLS, [], "1.0.0") as running_bench:
            return await running_bench.run(check | {"id": "X-1"}, way)
    return asyncio.run(go())


@linux
def test_the_corrected_r9_1_passes_with_correct_code_and_catches_wrong_code(tmp_path):
    check = look(fresh(CORRECTED), about="R9")[0]
    check["reading"] |= {"injury": False}
    mold = L_MOLD | {"readings": [*L_MOLD["readings"], {"name": "injury", "type": "yes_no", "question": "hurt?"}]}
    assert bench(tmp_path / "a", GOOD, check, mold).problems == []
    eager = GOOD.replace('        return deferred("R2")', '        ctx.act("desk_set_status", "x", message_id=message_id, status="with_staff")\n        return deferred("R2")')
    assert eager != GOOD and not bench(tmp_path / "b", eager, check, mold).passed


@linux
@pytest.mark.parametrize("args", [{"status": "with_staff"}, {"message_id": "m1", "status": "with_staff"}])
def test_a_right_state_that_is_overwritten_later_fails(tmp_path, args):
    check = checked(situation("damaged", ["R3"], {"damaged": True}, [(STATUS, args)], [PAY]), "R3")[0]
    assert bench(tmp_path / "a", GOOD, check).passed
    line = '        return finish(ctx, message_id, "with_staff", "", "R3")'
    worse = GOOD.replace(line, f'        finish(ctx, message_id, "with_staff", "", "R3")\n{line.replace("with_staff", "solved")}')
    result = bench(tmp_path / "b", worse, check)
    assert worse != GOOD and any("overwrote the state" in p for p in result.problems)
    assert "with_staff" not in " ".join(p for p in result.problems if "overwrote" in p) and "solved" in " ".join(result.private)


@linux
def test_the_state_for_the_time_of_waiting_must_be_set_before_the_decision(tmp_path):
    mold = fresh(MOLD)
    mold["rules"][1]["text"] += " While you wait for the approval, the message is with_staff, then solved."
    case = situation("wait", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000}), (STATUS, {"message_id": "m1", "status": "with_staff"}),
                                                           (PAY, {"amount": 20000}), (STATUS, {"message_id": "m1", "status": "solved"})], more=[decided("approved")])
    case["expect"]["calls"][1]["demanded_by"] = "While you wait for the approval, the message is with_staff, then solved"
    check = checked(case, "R2", mold=mold)[0]
    status = 'ctx.act("desk_set_status", "w", message_id={}, status="with_staff")\n'
    early = GOOD.replace('        return deferred("R2")', "        " + status.format("message_id") + '        return deferred("R2")')
    late = GOOD.replace("def pay(ctx, case, approval_id):\n", "def pay(ctx, case, approval_id):\n    " + status.format('case["message_id"]'))
    assert bench(tmp_path / "a", early, check, mold).problems == []
    assert any("only after the decision" in p for p in bench(tmp_path / "b", late, check, mold).problems)


@pytest.mark.parametrize("text,quote,decision,reason", [
    ("If the approval is rejected, set it to with_staff, then to solved.", "set it to with_staff, then to solved", "approved", "rejected approval"),
    ("Once the refund is approved, set it to with_staff, then to solved.", "set it to with_staff, then to solved", "rejected", "approval that was given"),
    ("While an approval is open it is with_staff, then solved.", "it is with_staff, then solved", None, "none is requested"),
    ("For schedule.weekly_report set it to with_staff, then to solved.", "set it to with_staff, then to solved", None, "event schedule.weekly_report"),
    ("Never in such a case set it to with_staff, then to solved.", "set it to with_staff, then to solved", None, "same record is expected to end")])
def test_a_quoted_rule_must_apply_to_the_events_of_the_check(text, quote, decision, reason):
    mold = fresh(MOLD)
    mold["rules"][1]["text"] += " " + text
    mold["events"].append({"kind": "schedule.weekly_report", "means": "", "payload": {}, "product_must": ""})
    states = [(STATUS, {"message_id": "m1", "status": s}) for s in ("with_staff", "solved")]
    first = [(ASK, {"amount": 20000})] + ([(PAY, {"amount": 20000})] if decision == "approved" else []) if decision else [(PAY, {"amount": 5000})]
    case = situation("x", ["R2"], {"deposit": 20000 if decision else 5000}, [*first, *states], more=[decided(decision)] if decision else [])
    next(c for c in case["expect"]["calls"] if c["tool"] == STATUS)["demanded_by"] = quote
    with pytest.raises(ValueError, match=reason):
        checked(case, "R2", mold=mold)
    if decision:  # the same words are fine for the event that they are about
        right = fresh(case)
        other = "rejected" if decision == "approved" else "approved"
        right["deliveries"][1]["payload"]["decision"] = other
        right["expect"]["calls"] = [c for c in right["expect"]["calls"] if c["tool"] != PAY]
        assert checked(right, "R2", mold=mold)


# --- 5. Discovery --------------------------------------------------------------------------------------------------------------------------------
ERRORS = [
    "Error: service unavailable", "503 Service Unavailable", "HTTP 502", "internal_error", "Internal server error", "An error occurred while asking.", "The request timed out.",
    {"status": "error", "message": "The assistant is busy"}, {"code": "timeout", "message": "Try again"}, {"answer": "Temporary problem", "code": "unavailable"},
    {"data": {"status": "error", "response": {"answer": "x"}}}, {"data": {"response": {"error": {"code": "x"}, "answer": "y"}}}, {"answer": "Service temporarily unavailable"},
    {"success": False, "message": "no"}, {"status": 503, "message": "later"}, {"answer": '{"error": "busy"}'}, {"isError": True, "text": "x"}, '{"status": "failed", "message": "x"}']


@pytest.mark.parametrize("reply", ERRORS)
def test_a_service_error_is_no_answer(tmp_path, reply):
    class Client:
        async def call(self, tool, arguments):
            return reply
    store, discovery = desk(tmp_path, Client(), team=1)
    asyncio.run(discovery.survey())
    rows = store.conversation("o")
    assert len(rows) == 2 and all(unanswered(r) for r in rows) and usable(rows) == set()


def test_people_who_speak_about_errors_are_still_heard():
    for text in ("500 cents per late day.", "500", "Our systems sometimes answer 503; try again with the same key.", "Error handling is done by Ana.", "with_staff",
                 "Service failures are rare, then we retry.", "Unavailable items are refunded.", "Timeouts happen; send it again.", "No.", "Failed payments go to finance."):
        assert reply_text(text) == text and reply_text({"answer": text, "status": "ok"}) == text


def test_an_error_settles_no_topic(tmp_path):
    class Busy(Talk):
        async def call(self, tool, arguments):
            return {"status": "error", "message": "The assistant is busy"}

    class Scripted:
        async def complete_json(self, stage, prompt, check, **_):
            return check({"topics": dict.fromkeys(TOPICS, "Q1"), "ask": [], "look": []})
    _, discovery = desk(tmp_path, Busy(), Scripted(), team=1)

    async def go():
        await discovery.survey()
        await discovery.interview()
    asyncio.run(go())
    assert discovery.findings.topics["T8"] == "NOT SETTLED: Q1 got no answer that can be used"

