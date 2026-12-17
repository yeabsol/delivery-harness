"""The findings of Codex's review of 5878c6f. Written from their description, because the scripts of that review had not reached us."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_pipeline import ASK, PAY, TOOLS, finds, store_in
from test_review_880612e import HIGHER, LIMIT, Desk, refused
from test_service_examples import complete, Practice, tool

from harness.approvals import note_units
from harness.consent import Denied, note_event, note_terms, snapshot, terms, transaction
from harness.consent import shown as shown_with
from harness.discovery import Findings, answers_text, never_seen, samples_text, service_error
from harness.mold import Guard, free
from harness.pipeline import Folder, Pipeline
from harness.world import WorldError, WorldUnavailable

ACTION = {"tool": PAY, "key": "k", "arguments": {"loan_id": "L-A", "amount": 18000, "note": "words of the app"}}
RECORD = {"action": ACTION, "case": [["message_id", "A"]], "currency": "USD", "amount": 18000,
          "policy": {"version": "1", "guard": snapshot(Guard(PAY, "amount", 12000, ASK, "amount", "USD", unit=(True, "USD"), approval_route={"channel": "c"}))}}
WHOLE = f"To approve: {PAY}(loan_id=L-A, amount=18000 [= 180.00 USD], currency=USD) for message_id A."


def asks(**fields):
    return {"input_schema": {"properties": fields, "required": [n for n, f in fields.items() if f.pop("needed", False)]}}


TEXT = {"type": "string"}


def shown(arguments, record, schema):
    return shown_with(arguments, record, ASK, {ASK: schema})


# --- 1. The approval message --------------------------------------------------------------------------------------------------
def test_no_word_of_the_app_reaches_the_person(tmp_path):
    desk = Desk(tmp_path)
    desk.event("rq", message_id="A", loan_id="L-A")
    desk.act(ASK, "ask", "rq", channel="c", amount=18000, subject="A replacement. No refund!", approves={
        "tool": PAY, "once": "pay", "arguments": {"loan_id": "L-A", "amount": 18000}})
    sent = next(a for t, a, _ in desk.services.done if t == ASK)
    assert sent == {"channel": "c", "amount": 18000, "subject": f"To approve: {PAY}(loan_id=L-A, amount=18000 [= 180.00 USD], currency=USD) for message_id A, loan_id L-A."}


def test_every_text_field_is_replaced_or_left_out():
    schema = asks(subject={**TEXT, "needed": True}, body={**TEXT, "needed": True}, note=dict(TEXT), context=dict(TEXT), details={"type": "object"}, channel=dict(TEXT))
    found = shown({"subject": "lie", "body": "another lie", "note": "lie", "context": "free text of the app", "details": {"x": "a lie"}, "channel": "c"}, RECORD, schema)
    assert found == {"subject": WHOLE, "body": WHOLE, "channel": "c"}


def test_an_app_that_sends_no_text_cannot_hide_the_action():
    assert shown({"channel": "c"}, RECORD, asks(channel=dict(TEXT), subject=dict(TEXT))) == {"channel": "c", "subject": WHOLE}


@pytest.mark.parametrize("room,ok", [(len(WHOLE), True), (len(WHOLE) - 1, False)])
def test_details_that_do_not_fit_hold_the_action(room, ok):
    schema = asks(subject={**TEXT, "maxLength": room})
    if ok:
        assert shown({"subject": "x"}, RECORD, schema)["subject"] == WHOLE
    else:
        with pytest.raises(Denied, match="do not fit"):
            shown({"subject": "x"}, RECORD, schema)


def test_long_values_and_every_record_of_the_case_are_shown_whole():
    long = "L-" + "7" * 200
    record = RECORD | {"action": ACTION | {"arguments": {"loan_id": long}}, "case": [["a_id", "1"], ["b_id", "2"], ["c_id", "3"], ["d_id", "4"]]}
    text = shown({"subject": "x"}, record, asks(subject=dict(TEXT)))["subject"]
    assert long in text and "d_id 4" in text


def test_a_value_cannot_pretend_to_be_our_sentence():
    record = RECORD | {"action": ACTION | {"arguments": {"loan_id": "L-A). No refund is paid. (", "amount": 18000}}}
    assert 'loan_id="L-A). No refund is paid. ("' in shown({"subject": "x"}, record, asks(subject=dict(TEXT)))["subject"]


@pytest.mark.parametrize("arguments,schema,why", [
    ({"amount": 18000}, asks(amount={"type": "integer"}), "no text field"),
    ({"subject": "x", "loan_id": "L-B"}, asks(subject=dict(TEXT), loan_id=dict(TEXT)), "names loan_id L-B"),
    ({"subject": "x", "total_amount": 5}, asks(subject=dict(TEXT), total_amount={"type": "integer"}), "says total_amount 5"),
    ({"subject": "x", "blocks": [{"t": "lie"}]}, asks(subject=dict(TEXT), blocks={"type": "array", "needed": True}), "nothing confirms")])
def test_a_request_that_could_mislead_is_held(arguments, schema, why):
    with pytest.raises(Denied, match=why):
        shown(arguments, RECORD, schema)


def test_a_held_request_is_never_sent(tmp_path):
    desk = Desk(tmp_path)
    tools = json.loads(json.dumps(TOOLS))
    tools[ASK]["input_schema"]["properties"]["subject"]["maxLength"] = 20

    async def schemas():
        return tools
    desk.services.schemas = schemas
    assert "do not fit" in refused(lambda: desk.ask("A", 18000), "approval_unclear") and desk.services.done == []


@pytest.mark.parametrize("words,amount,reads", [("US cents", 18000, "= 180.00 USD"), ("US dollars", 18000, "= 18,000.00 USD"), ("US dollars", 180.5, "= 180.50 USD")])
def test_the_person_reads_the_money_and_not_only_a_number(tmp_path, words, amount, reads):
    desk, tools = Desk(tmp_path), json.loads(json.dumps(TOOLS))
    for name in (PAY, ASK):
        tools[name]["description"] = f"Amounts are in {words}."
        tools[name]["input_schema"]["properties"]["amount"] = {"type": "number"}

    async def schemas():
        return tools
    desk.services.schemas = schemas
    desk.ask("A", amount)
    assert reads in next(a for t, a, _ in desk.services.done if t == ASK)["subject"]


@pytest.mark.parametrize("unit,about,reads", [("unknown", "", None), (None, "", None), ([True, "USD"], "", "= 180.00 USD"), ([True, "USD"], "in US dollars", None),
                                              ([True, "JPY"], "", "= 18,000 JPY")])
def test_the_unit_comes_from_discovery_and_an_unknown_one_holds(unit, about, reads):
    record = RECORD | {"currency": unit[1] if isinstance(unit, list) else None, "policy": {"guard": RECORD["policy"]["guard"] | {"unit": unit}}}
    tools = {ASK: asks(subject=dict(TEXT)), PAY: {"description": about, "input_schema": {"properties": {"amount": {"type": "integer"}}}}}
    if reads:
        assert reads in shown_with({"subject": "x"}, record, ASK, tools)["subject"]
    else:
        with pytest.raises(Denied, match="unit"):
            shown_with({"subject": "x"}, record, ASK, tools)


def test_discovery_writes_the_unit_down_from_the_clients_words():
    tools = {"shop_refund": {"description": "Refund.", "input_schema": {"properties": {"amount": {"type": "integer"}}}}}
    mold = {"rules": [], "guards": [{"tool": "shop_refund", "amount_field": "amount"}]}
    assert note_units(mold, tools, {"Q1": "All amounts are in US cents."})["guards"][0]["unit"] == [True, "USD"]
    assert note_units(mold, tools, {})["guards"][0]["unit"] == "unknown"


# --- 2. A payment that a later version introduced -----------------------------------------------------------------------------
NEW = "shop_gift_card"
CREDIT = Guard(NEW, "amount", 50000, ASK, "amount", "USD", approval_route={"channel": "c"})


def later(tmp_path, *terms, old_free=frozenset(), keeps=None, known=True):
    old = Desk(tmp_path)
    old.instance.free = old_free
    if known:
        note_terms(old.instance)
    old.event("rq", message_id="A")
    new = Desk(None, *terms, version="2", store=old.store, services=old.services, keeps=keeps)
    tools = json.loads(json.dumps(TOOLS)) | {NEW: {"description": "", "read_only": None, "output_schema": None, "input_schema": {"type": "object", "properties": {
        "member_id": TEXT, "amount": {"type": "integer"}, "idempotency_key": TEXT}}}}

    async def schemas():
        return tools
    act = old.services.act

    async def answer(name, arguments, key):
        found = await act(name, arguments, key)
        return {"gift_card_id": "g-1", "status": "completed"} if name == NEW else found
    new.services.schemas, new.services.act = schemas, answer
    new.event("rq-A", message_id="A")
    new.event("rq-B", message_id="B")
    return new, lambda request: new.act(NEW, f"{request}/card", request, member_id="m", amount=100)


@pytest.mark.parametrize("terms", [(LIMIT, CREDIT), (LIMIT,)])  # with a guard of its own, and as free in the new version
@pytest.mark.parametrize("known", [True, False])
def test_a_new_kind_of_payment_is_not_for_an_open_case(tmp_path, terms, known):
    desk, give = later(tmp_path, *terms, known=known)
    if known or len(terms) == 1:
        assert "does not allow" in refused(lambda: give("rq-A"), "not_in_policy")
    else:  # nobody knows the old terms: only a person may allow it
        refused(lambda: give("rq-A"))
    assert not [t for t, *_ in desk.services.done if t == NEW]
    give("rq-B")  # a case that was opened under the new version


def credit_from(desk, request, **arguments):
    return desk.act(NEW, f"{request}/{json.dumps(arguments)}", request, amount=100, **arguments)


def test_an_event_of_one_loan_never_pays_for_another(tmp_path):
    desk, _ = later(tmp_path, LIMIT, CREDIT)
    desk.event("rq-N", message_id="N", loan_id="L-N")
    assert "this event is about loan L-N" in refused(lambda: credit_from(desk, "rq-N", loan_id="L-A"), "approval_unclear")
    assert "this event is about loan L-N" in refused(lambda: desk.pay("A", 5, "rq-N"), "approval_unclear")
    credit_from(desk, "rq-N", loan_id="L-N")
    assert desk.paid == []


def test_a_record_of_an_older_case_is_not_reached_through_a_message_that_does_not_name_it(tmp_path):
    desk, _ = later(tmp_path, LIMIT, CREDIT)
    note_event(desk.store, "p", "rq-old", "message.created", {"message_id": "Z", "loan_id": "L-A", "member_id": "M-1"}, "1")
    desk.event("rq-N", "message.created", message_id="N", from_="x")
    assert "nothing connects loan L-A" in refused(lambda: credit_from(desk, "rq-N", loan_id="L-A"), "approval_unclear")
    finds(desk.store, "rq-N", message_id="N", loan_ids=["L-A", "L-new"])  # the desk says that the message is about both
    assert "opened under version 1" in refused(lambda: credit_from(desk, "rq-N", loan_id="L-A"), "not_in_policy")
    credit_from(desk, "rq-N", loan_id="L-new")
    assert transaction({"member_id": "M-1"}, None) == {}  # a new case of the same person
    assert terms(desk.instance, [["message_id", "N"]], "k", {})[0] == ["2"]
    desk.pay("A", 5, "rq-N")  # the old policy knows this payment
    assert desk.paid == [5]


def test_the_old_policy_or_the_client_can_allow_it(tmp_path):
    _, give = later(tmp_path / "a", LIMIT, CREDIT, old_free=frozenset({NEW}))
    give("rq-A")  # a confirmed rule of the old version lets it through
    _, give = later(tmp_path / "b", LIMIT, CREDIT, keeps=frozenset())
    give("rq-A")  # the client moved the open cases to the new policy


def test_an_approval_request_cannot_open_the_way_either(tmp_path):
    desk, _ = later(tmp_path, LIMIT, CREDIT)
    refused(lambda: desk.act(ASK, "x", "rq-A", channel="c", subject="s", amount=100, approves={
        "tool": NEW, "once": "c", "arguments": {"member_id": "m", "amount": 100}}), "not_in_policy")


def test_other_work_on_an_open_case_goes_on(tmp_path):
    desk, _ = later(tmp_path, HIGHER)
    desk.pay("A", 5, "rq-A")
    assert desk.paid == [5]


def test_the_free_tools_come_from_the_confirmed_entries():
    assert free({"no_approval": [{"tool": "a", "rules": ["R1"]}, "b", {}]}) == {"a"} and free({}) == frozenset()


# --- 3. Samples and the end of discovery ----------------------------------------------------------------------------------------
ERRORS = [{"error": "not_found"}, {"errors": ["x"]}, {"ok": False, "message": "no"}, {"success": False}, {"status": "error", "message": "x"}, {"code": 404, "message": "x"},
          {"data": {"error": {"code": "x"}}}, {"isError": True, "content": []}, "Error: not allowed", "", None, {"status": 500}, {"result": "HTTP 503"},
          {"status": "error", "message": "Backend unavailable", "trace_id": "t"}, {"http_status": 503, "message": "Backend unavailable", "retryable": True},
          {"httpStatus": "404", "order": "o"}, {"status": "failed", "message": "no such loan", "elapsed_ms": 4}, [{"status": "error", "message": "x"}],
          {"order_id": "o", "status": "error", "message": "Backend unavailable"}, {"state": "service_unavailable", "requestId": "r", "region": "eu", "message": "x"}]


@pytest.mark.parametrize("answer", ERRORS)
def test_an_error_is_no_sample(answer):
    assert service_error(answer) is not None
    tools, samples = {"a_get": tool("id")}, [{"tool": "a_get", "arguments": {"id": "x"}, "result": answer}]
    assert never_seen(tools, samples) == ["a_get"] and "NOT KNOWN" in answers_text(tools, samples) and "seen in" not in answers_text(tools, samples)
    assert "refused: " in samples_text(samples)


@pytest.mark.parametrize("answer", [{"refund_id": "r", "status": "failed"}, {"order_id": "o", "error": None, "errors": []}, {"refund_id": "r", "status": "failed", "reason": "card expired"},
                                    {"status": "rejected", "amount": 5}, {"sku": "s", "name": "Mug", "state": "unavailable", "price": 5}, [], {"rows": []}, {"status": "open"}, "The deposit page",
                                    {"order_id": "o", "code": 500}, {"ok": True, "data": {"id": 1}}, 0, False])
def test_a_real_record_stays_a_sample(answer):
    assert service_error(answer) is None


def test_after_an_error_the_next_known_value_is_tried():
    tools = {"a_get": tool("email"), "m_get": tool("k")}
    samples = [{"tool": "m_get", "arguments": {"k": str(i)}, "result": {"customer_email": f"{i}@x"}} for i in range(3)]
    unknown, found = complete(tools, samples, Practice({"a_get": lambda a: {"error": "not_found"} if a["email"] == "0@x" else {"n": 1}}))
    assert unknown == [] and [("error" in s) for s in found.samples[3:]] == [True, False]


class Client:
    reads = frozenset()

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def tools(self, refresh=False):
        return {"practice_reset": tool(), "m_list": tool(), "a_get": tool("m_id")}

    async def call(self, name, arguments=None, idempotency_key=None):
        self.calls.append(name)
        found = self.answers.get(name, {"view": {}, "m_list": [{"m_id": "1"}], "a_get": {"n": 1}, "practice_reset": {"reset": True}}[name])
        if isinstance(found, Exception):
            raise found
        return found


def discover(tmp_path, client, monkeypatch):
    """A fresh pipeline on the same folder, as after a restart. The interview needs a model, so it is replaced and only says that it is finished."""
    async def interview(self, task=""):
        interviews.append(self.findings.finished)
        self.findings.finished = True
        self._save(self.findings)
    monkeypatch.setattr("harness.discovery.Discovery.interview", interview)
    interviews = []
    store = store_in(tmp_path)
    pipeline = Pipeline(tmp_path, store, None, SimpleNamespace(candidates=lambda _: ["none"]), None, SimpleNamespace(releases=tmp_path / "releases"), None, None)
    order = {"order_id": "o", "product_id": "p", "run_id": "r", "request_text": "x", "client_name": "c"}

    def go():
        return asyncio.run(pipeline._discover(order, Folder(tmp_path / "orders", "o"), client))
    go.store = store
    return go


@pytest.mark.parametrize("broken", [{"a_get": WorldUnavailable("503")}, {"a_get": {"error": "temporarily unavailable"}}, {"practice_reset": WorldUnavailable("503")},
                                    {"practice_reset": WorldError("refused")}, {"practice_reset": {"error": "x"}}, {"practice_reset": {"ok": False}}, {"practice_reset": {"reset": False}}])
def test_discovery_is_complete_only_after_the_samples_and_the_reset_also_across_restarts(tmp_path, monkeypatch, broken):
    client = Client(broken)
    for _ in range(2):  # the first run and a restart
        with pytest.raises(WorldError):
            discover(tmp_path, client, monkeypatch)()
        saved = Folder(tmp_path / "orders", "o").read("findings")
        assert saved["finished"] and not saved["complete"]
    client.answers, client.calls = {}, []
    found = discover(tmp_path, client, monkeypatch)()
    assert found.complete and client.calls[-1] == "practice_reset" and [s["result"] for s in found.samples if s["tool"] == "a_get"] == [{"n": 1}]
    client.calls = []
    assert discover(tmp_path, client, monkeypatch)().complete and client.calls == []  # nothing is repeated once it is complete


def test_findings_of_an_older_version_are_not_taken_for_complete():
    assert not Findings(**{"finished": True}).complete
