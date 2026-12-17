"""The four findings of Codex's review of 76dc578, beyond its own two scripts."""

import asyncio
import json

import httpx2
import pytest
from test_pipeline import ASK, PAY, TOOLS, finds, store_in
from test_review_5878c6f import CREDIT, NEW, RECORD, TEXT, asks, credit_from, later
from test_review_880612e import HIGHER, LIMIT, Desk, refused

from harness.approvals import service_unit
from harness.consent import Denied, identities, note_event, note_terms, shown, terms, transaction
from harness.discovery import did_reset
from harness.gateway import LiveWorld, NotNow
from harness.mold import Guard
from harness.store import RunStopped
from harness.world import OperationLog, RetryPolicy, WorldClient


# --- 1. The stop, immediately before the call -----------------------------------------------------------------------------------
class Service:
    """An MCP service that stops the run at a chosen moment of the conversation."""

    def __init__(self, store, stop_at, fail_first=False):
        self.store, self.stop_at, self.fail_first, self.methods = store, stop_at, fail_first, []

    async def __call__(self, request):
        message = json.loads(await request.aread())
        method = message["method"]
        self.methods.append(method)
        if method == self.stop_at and (not self.fail_first or self.methods.count("tools/call")):
            self.store.stop_run("r", "by hand")
        if method == "initialize":
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": {
                "protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "s", "version": "1"}}})
        if method.startswith("notifications/"):
            return httpx2.Response(202)
        if method in ("tools/call", "tools/list"):
            if self.fail_first and self.methods.count("tools/call") == 1:
                return httpx2.Response(503)
            result = {"content": [], "structuredContent": {"refund_id": "r-1", "reset": True}} if method == "tools/call" else {"tools": []}
            return httpx2.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Method not found"}})


SCHEMAS = {name: {"description": "", "output_schema": None, "read_only": read, "input_schema": {"properties": fields}} for name, read, fields in (
    ("practice_reset", None, {}), ("loans_get", True, {}), ("loans_refund", None, {"idempotency_key": TEXT}), ("mark_build_complete", None, {}))}


def client_on(store, service, role, attempts=1):
    client = WorldClient("http://127.0.0.1:1/mcp", "t", role, transport=httpx2.MockTransport(service), retry=RetryPolicy(attempts=attempts, base_delay_s=0.01),
                         stopped=lambda: store.stopped("r"), operations=OperationLog(store, "p", "o"))
    client._schemas = SCHEMAS
    return client


@pytest.mark.parametrize("role,tool,key", [("factory", "practice_reset", None), ("factory", "loans_get", None), ("factory", "mark_build_complete", None), ("app", "loans_refund", "k")])
def test_a_stop_while_the_connection_opens_holds_the_call(tmp_path, role, tool, key):
    store = store_in(tmp_path)
    service = Service(store, "notifications/initialized")
    with pytest.raises(RunStopped) as error:
        asyncio.run(client_on(store, service, role).call(tool, idempotency_key=key))
    assert "tools/call" not in service.methods and error.value.sent is False
    assert store.all("SELECT * FROM business_actions") == []  # nothing looks as if it had been sent
    store.resume_run("r")
    service.stop_at = None
    asyncio.run(client_on(store, service, role).call(tool, idempotency_key=key))
    assert service.methods.count("tools/call") == 1


def test_a_stop_while_the_connection_opens_also_holds_the_list_of_services(tmp_path):
    store = store_in(tmp_path)
    service = Service(store, "notifications/initialized")
    client = client_on(store, service, "factory")
    client._schemas = None
    with pytest.raises(RunStopped):
        asyncio.run(client.tools())
    assert "tools/list" not in service.methods


def test_after_an_unclear_attempt_a_stop_does_not_claim_that_nothing_was_sent(tmp_path):
    store = store_in(tmp_path)
    service = Service(store, "notifications/initialized", fail_first=True)
    with pytest.raises(NotNow) as error:
        asyncio.run(LiveWorld(client_on(store, service, "app", attempts=3), None).act("loans_refund", {}, "k"))
    assert service.methods.count("tools/call") == 1 and error.value.unsent is False


def test_a_payment_that_the_stop_held_back_is_made_once_after_the_run_goes_on(tmp_path):
    desk = Desk(tmp_path)
    desk.event("rq-A", message_id="A")
    plain, held = desk.services.act, []

    async def act(tool, arguments, key):
        if not held:
            held.append(key)
            error = NotNow("the run is stopped")
            error.unsent = True
            raise error
        return await plain(tool, arguments, key)
    desk.services.act = act
    with pytest.raises(NotNow):
        desk.pay("A", 100, "rq-A")
    assert desk.store.all("SELECT * FROM business_actions") == []
    desk.pay("A", 100, "rq-A")
    assert desk.paid == [100]


# --- 2. The transaction and its case, before the policy ----------------------------------------------------------------------------
@pytest.mark.parametrize("values,found", [
    ({"loan_id": "1"}, {"loan": {"1"}}), ({"loanRef": "L-1"}, {"loan": {"L-1"}}), ({"loan": {"id": "L-1", "state": "open"}}, {"loan": {"L-1"}}), ({"loan": "L-1"}, {"loan": {"L-1"}}),
    ({"order_ids": ["1", "2"]}, {"order": {"1", "2"}}), ({"agreement_reference": "A"}, {"agreement": {"A"}}), ({"loan_uuid": "u"}, {"loan": {"u"}}), ({"booking_code": "B"}, {"booking": {"B"}}),
    ({"customer_id": "c", "event_id": "e", "product_id": "p", "approval_id": "a", "amount": 5, "reason_code": "x", "id": "z", "loan_id": ""}, {})])
def test_every_spelling_of_a_record_is_found(values, found):
    assert identities(values) == found


def needs(**fields):
    return {"input_schema": {"properties": fields, "required": list(fields)}}


def test_the_service_decides_which_argument_names_the_record():
    assert transaction({"deal": "D-77", "amount": 5, "note": "for D-1"}, needs(deal=TEXT, amount={"type": "integer"}, note=TEXT)) == {"deal": {"D-77"}}
    assert transaction({"method": "card", "due_on": "2026-01-01"}, needs(method=TEXT, due_on=TEXT)) == {}
    assert transaction({"loan_ref": "L", "reference": "refund 1"}, None) == {"loan": {"L"}}
    assert transaction({"reference": "L-1"}, needs(reference=TEXT)) == {"reference": {"L-1"}}


@pytest.mark.parametrize("arguments", [{"amount": 5}, {"loan_ref": " "}, {"loan_ref": {"x": 1}}, {"member_id": "M"}, {"reference": "refund 1"}])
def test_a_payment_that_does_not_say_what_it_is_for_is_held(arguments):
    with pytest.raises(Denied, match="does not say what it is for"):
        transaction(arguments, {"input_schema": {"properties": {"loan_ref": TEXT, "member_id": TEXT, "reference": TEXT}}})


def test_another_name_for_the_same_record_does_not_open_a_new_case(tmp_path):
    desk, _ = later(tmp_path, LIMIT, CREDIT)
    note_event(desk.store, "p", "rq-old", "loan.returned", {"loan_id": "L-901"}, "1")
    desk.event("rq-N", message_id="N")
    refused(lambda: credit_from(desk, "rq-N", agreement_ref="L-901"), "approval_unclear")  # nothing connects it with the message
    finds(desk.store, "rq-N", message_id="N", agreement="L-901")
    refused(lambda: credit_from(desk, "rq-N", agreement_ref="L-901"), "not_in_policy")


def test_a_record_that_only_a_payment_named_keeps_its_case(tmp_path):
    old = Desk(tmp_path, HIGHER)
    old.event("rq-old", message_id="A")
    old.pay("A", 5, "rq-old")  # the app looked the loan up; no event ever named it
    new = Desk(None, LIMIT, version="2", store=old.store, services=old.services)
    new.event("rq-N", message_id="N")
    assert terms(new.instance, [["message_id", "N"]], "k", {"loan": {"L-A"}})[0] == ["1", "2"]


@pytest.mark.parametrize("first,then", [(LIMIT, HIGHER), (HIGHER, LIMIT)])
def test_a_new_message_about_an_old_loan_gets_past_neither_limit(tmp_path, first, then):
    old = Desk(tmp_path, first)
    note_terms(old.instance)
    old.event("rq-old", message_id="A", loan_id="L-A")
    new = Desk(None, then, version="2", store=old.store, services=old.services)
    new.event("rq-N", message_id="N")
    finds(new.store, "rq-N", message_id="N", loan_number="L-A")
    low = min(first.limit, then.limit)
    refused(lambda: new.act(PAY, "x", "rq-N", loan_id="L-A", amount=low + 1))
    new.act(PAY, "x", "rq-N", loan_id="L-A", amount=low)
    request = new.act(ASK, "ask", "rq-N", channel="c", subject="s", amount=low + 1, approves={"tool": PAY, "once": "y", "arguments": {"loan_id": "L-A", "amount": low + 1}})["approval_id"]
    new.act(PAY, "y", new.decide(request, low + 1), request, loan_id="L-A", amount=low + 1)  # one approval satisfies both
    assert new.paid == [low, low + 1]


def test_terms_that_cannot_be_compared_need_an_approval(tmp_path):
    old = Desk(tmp_path, LIMIT)
    note_terms(old.instance)
    old.event("rq-old", message_id="A", loan_id="L-A")
    new = Desk(None, Guard(PAY, "amount", 12000, ASK, "amount", "USD", per="case", approval_route={"channel": "c"}), version="2", store=old.store, services=old.services)
    new.event("rq-N", message_id="N")
    finds(new.store, "rq-N", message_id="N", loan_number="L-A")
    assert "not settled" in refused(lambda: new.act(PAY, "x", "rq-N", loan_id="L-A", amount=1))


# --- 3. The reset ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [
    {"reset": True, "result": False}, {"reset": True, "success": None}, {"reset": True, "status": "pending"}, {"reset": True, "failed": 2}, {"ok": True, "result": {"done": False}},
    {"reset": True, "state": "not reset"}, {"reset": "false"}, {"reset": True, "errors": ["x"]}, {"reset": True, "message": "The reset could not be finished: timeout"}, {"reset": 0},
    {"status": "ok", "remaining": 3}, {"reset": True, "isComplete": False}, {"reset": True, "pending": True}, {"code": 503, "reset": True}, [{"reset": True}, {"reset": False}],
    {"reset": True, "data": {"status": "partial"}}, "not reset", "false", False])
def test_a_contradictory_reset_is_no_reset(answer):
    assert not did_reset(answer)


@pytest.mark.parametrize("answer", [
    {"reset": True}, {"ok": True, "error": None, "errors": []}, {"reset": True, "result": "practice copy is back in its starting state"}, {"status": "reset", "failed": 0, "warnings": []},
    {"success": True, "code": 200, "retryable": False, "replayed": False}, {"reset": True, "message": "Done, without errors"}, {"result": None, "reset": True}, "ok", "The practice copy was reset.",
    {"status": "ok", "orders": 12, "tickets": 0}, {"reset": True, "state": {"orders": 3}}, {}])
def test_a_consistent_reset_counts(answer):
    assert did_reset(answer)


# --- 4. The approval text and its fields ------------------------------------------------------------------------------------------
def test_a_bare_currency_code_is_no_unit():
    tools = {PAY: {"description": "Amounts are in USD.", "input_schema": {"properties": {"amount": {"type": "number"}}}}}
    assert service_unit(PAY, "amount", tools, []) == (False, "USD") and service_unit(PAY, "amount", tools, [], explicit=True) is None
    assert service_unit(PAY, "amount", tools, ["All amounts are in US dollars."], explicit=True) == (False, "USD")


def ask_with(schema, about="Amounts in US cents.", record=RECORD, **arguments):
    return shown({"subject": "x"} | arguments, record, ASK, {ASK: asks(subject=dict(TEXT), channel=dict(TEXT), **schema), PAY: {"description": about, "input_schema": {"properties": {"amount": {"type": "integer"}}}}})


def test_nothing_unproven_is_passed_on():
    found = ask_with({}, banner="NO-REFUND", display_amount="0", urgent=True, count=3, approver="olek", channel="c", loan_id="L-A", total_amount=18000, currency="USD", tags=["x"], url="http://x")
    assert sorted(found) == ["channel", "currency", "loan_id", "subject", "total_amount"]


def test_a_required_field_is_proven_replaced_or_holds_the_request():
    found = ask_with({"headline": {**TEXT, "needed": True}, "level": {"enum": ["low", "high"], "needed": True}}, headline="NO-REFUND", level="high")
    assert found["headline"] == found["subject"] and found["headline"].startswith("To approve: ") and found["level"] == "high"
    for schema, value in (({"urgent": {"type": "boolean", "needed": True}}, {"urgent": True}), ({"ticket_id": {**TEXT, "needed": True}}, {"ticket_id": "T-9"})):
        with pytest.raises(Denied, match="nothing confirms"):
            ask_with(schema, **value)


@pytest.mark.parametrize("more", [{"currency": "EUR"}, {"loan_ref": "L-B"}, {"total_amount": 5}])
def test_a_field_that_contradicts_the_action_holds_the_request(more):
    with pytest.raises(Denied):
        ask_with({}, **more)


@pytest.mark.parametrize("about,currency", [("Amounts in euro cents.", "USD"), ("Amounts in minor units.", None), ("Amounts in EUR.", "USD")])
def test_an_unknown_or_contradictory_currency_holds_the_request(about, currency):
    guard = RECORD["policy"]["guard"] | {"currency": currency, "unit": [True, currency]}
    with pytest.raises(Denied, match="currency"):
        ask_with({}, about, RECORD | {"currency": currency, "policy": {"guard": guard}})


def test_the_tools_of_the_rehearsal_need_no_person_because_of_this():
    assert service_unit(PAY, "amount", TOOLS, [], explicit=True) == (True, "USD") and NEW not in TOOLS
