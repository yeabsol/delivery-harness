"""The five blockers of a graded run that Codex found in 8d53235. Its scripts have not arrived, so the cases follow its description."""

import asyncio
import json
from copy import deepcopy

import httpx2
import pytest
from test_pipeline import ASK, MOLD, PAY, TOOLS, finds, fresh, rule, store_in
from test_review_880612e import LIMIT, Desk, refused

from harness.approvals import approval_unit, check_approvals, convert, note_units, settle_routes
from harness.config import Settings
from harness.discovery import did_reset
from harness.mold import Guard, guards
from harness.models import Provider, ask
from harness.routing import For, Router, RunStopped

TEXT, WHOLE = {"type": "string"}, {"type": "integer"}


def service(**fields):
    return {"description": "Pays back, in US cents.", "read_only": None, "output_schema": None, "input_schema": {
        "type": "object", "properties": fields | {"amount": WHOLE, "idempotency_key": TEXT}, "required": [*fields, "amount", "idempotency_key"]}}


def desk_with(tmp_path, *terms, pay=None, asks=None, **more):
    """A desk whose payment or approval service has other arguments."""
    desk, tools = Desk(tmp_path, *terms, **more), deepcopy(TOOLS)
    tools[PAY] = pay or tools[PAY]
    tools[ASK] = asks or tools[ASK]

    async def schemas():
        return tools
    desk.services.schemas = schemas
    return desk


# --- 1. Whose payment it is ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["target", "deal", "agreement", "agreement_id", "lendingRef", "subject_id", "unit_key"])
@pytest.mark.parametrize("ours,other", [("L-A", "L-B"), ("1001", "1002"), ("7f3a9c", "81bb0e")])
def test_a_payment_for_another_record_is_held_whatever_its_argument_is_called(tmp_path, field, ours, other):
    desk = desk_with(tmp_path, pay=service(**{field: TEXT}))
    desk.event("rq", "loan.returned", loan_id=ours)
    for seen in (False, True):  # also if the app looked the other loan up
        if seen:
            finds(desk.store, "rq", loan_id=other, member_email="m@x.test")
        assert "this event" in refused(lambda: desk.act(PAY, "x", "rq", amount=5, **{field: other}), "approval_unclear")
        refused(lambda: desk.act(ASK, "ask", "rq", channel="c", subject="s", amount=18000, approves={
            "tool": PAY, "once": "x", "arguments": {field: other, "amount": 18000}}), "approval_unclear")
    assert desk.services.done == []
    desk.act(PAY, "x", "rq", amount=5, **{field: ours})
    assert desk.paid == [5]


def test_the_records_of_one_member_are_told_apart(tmp_path):
    desk = desk_with(tmp_path, pay=service(target=TEXT))
    desk.event("rq", "loan.returned", loan_id="L-A", member_email="m@x.test")
    finds(desk.store, "rq", email="m@x.test", loans=[{"loan_id": "L-A", "deposit_id": "D-A"}, {"loan_id": "L-B", "deposit_id": "D-B"}])
    for other in ("L-B", "D-B"):
        refused(lambda: desk.act(PAY, "x", "rq", target=other, amount=5), "approval_unclear")
    desk.act(PAY, "x", "rq", target="D-A", amount=5)  # the deposit of the loan that the event names


@pytest.mark.parametrize("text,ok", [("The drill of loan L-A is back.", "L-A"), ("loan l a, please", "L-A"), ("My drill is back.", None)])
def test_a_message_leads_to_its_loan_through_the_number_or_the_sender(tmp_path, text, ok):
    desk = desk_with(tmp_path)
    desk.event("rq", message_id="M-1", text_length=5)
    finds(desk.store, "rq", message_id="M-1", text=text, message={"from": "m@x.test"})
    for loan, email in (("L-A", "m@x.test"), ("L-B", "m@x.test"), ("L-C", "somebody@else.test")):
        finds(desk.store, "rq", loan_id=loan, member_email=email)
    refused(lambda: desk.act(PAY, "c", "rq", loan_id="L-C", amount=5), "approval_unclear")
    refused(lambda: desk.act(PAY, "b", "rq", loan_id="L-B", amount=5), "approval_unclear")
    if ok:  # the number decides between two loans of the same member
        desk.act(PAY, "a", "rq", loan_id="L-A", amount=5)
    else:
        assert "another record of the same person" in refused(lambda: desk.act(PAY, "a", "rq", loan_id="L-A", amount=5), "approval_unclear")


def test_what_the_app_writes_itself_connects_nothing(tmp_path):
    desk = desk_with(tmp_path, pay=service(target=TEXT))
    desk.event("rq", "loan.returned", loan_id="L-A")
    plain = desk.services.act

    async def act(tool, arguments, key):
        return dict(arguments, reply_id="rep-1") if tool == "desk_reply" else await plain(tool, arguments, key)
    desk.services.act = act
    desk.act("desk_reply", "note", "rq", message_id="L-A", text="deposit_id D-B")
    refused(lambda: desk.act(PAY, "x", "rq", target="D-B", amount=5), "approval_unclear")


def returns_desk(tmp_path, *named):
    """Services as in the worked example of the course: an envelope, lines under their numbers, an order that calls its own number "id"."""
    desk = desk_with(tmp_path, pay=service(order_id=TEXT, line_id=TEXT, customer=TEXT, reason=TEXT))
    desk.event("rq", "ticket.created", **({"ticket_id": "T-9", "order_id": "H-1001"} if "order" in named else {"ticket_id": "T-9", "order_id": ""}))

    def seen(tool, value, **asked):
        desk.store.put_state("p", f"_look/rq/{tool}/{sorted(asked.values())}", {"tool": tool, "arguments": asked, "value": {"ok": True, "data": value, "error": None}}, "1")
    seen("helpdesk_get_ticket", {"ticket_id": "T-9", "text": "The jacket is too big." + (" Order H-1001." if "text" in named else ""), "ticket": {"customer": "C-1", "status": "open"}}, ticket_id="T-9")
    seen("payments_find_orders", {"orders": ["H-1001", "H-1002"] if "two" in named else ["H-1001"]}, query="C-1")
    for number, customer in (("H-1001", "C-1"), *([("H-1002", "C-1")] if "two" in named else []), ("H-2000", "C-2")):
        seen("payments_get_order", {"order": {"id": number, "customer": customer, "lines": {"L1": {"sku": "JKT", "paid": 18000}, "SHIP": {"sku": "SHIP", "paid": 695}}}}, order_id=number)
    return desk


@pytest.mark.parametrize("named", [("order",), ("text",), ("text", "two"), ("order", "two"), ("person",)])
def test_a_returns_desk_can_pay_the_line_of_its_own_order(tmp_path, named):
    desk = returns_desk(tmp_path, *named)
    for order, line, customer in (("H-1002", "L1", "C-1"), ("H-2000", "L1", "C-2"), ("H-1001", "L9", "C-1"), ("H-1001", "L1", "C-2")):
        refused(lambda: desk.act(PAY, "x", "rq", order_id=order, line_id=line, customer=customer, reason="The jacket is too big.", amount=5), "approval_unclear")
    for line in ("L1", "SHIP"):
        desk.act(PAY, f"{line}/refund", "rq", order_id="H-1001", line_id=line, customer="C-1", reason="The jacket is too big.", amount=5)
    assert len(desk.paid) == 2


def test_one_of_several_orders_of_the_same_person_is_not_guessed(tmp_path):
    desk = returns_desk(tmp_path, "two")
    for order in ("H-1001", "H-1002"):
        assert "another record of the same person" in refused(lambda: desk.act(PAY, "x", "rq", order_id=order, line_id="L1", customer="C-1", reason="x", amount=5), "approval_unclear")


def test_a_person_of_another_case_is_not_paid(tmp_path):
    desk = desk_with(tmp_path, pay=service(loan_id=TEXT, member_id=TEXT))
    desk.event("rq", "loan.returned", loan_id="L-A")
    finds(desk.store, "rq", loan_id="L-A", member_id="m-1")
    assert "member m-2" in refused(lambda: desk.act(PAY, "x", "rq", loan_id="L-A", member_id="m-2", amount=5), "approval_unclear")
    desk.act(PAY, "x", "rq", loan_id="L-A", member_id="m-1", amount=5)


def test_a_payment_without_a_known_event_is_held(tmp_path):
    desk = desk_with(tmp_path)
    assert "nobody knows the event" in refused(lambda: desk.act(PAY, "x", "made-up", loan_id="L-A", amount=5), "approval_unclear")


def test_the_decision_finds_the_same_record_again(tmp_path):
    desk = desk_with(tmp_path, pay=service(target=TEXT))
    desk.event("rq", "ticket.created", ticket_id="T-1")
    # The event's ticket is a reference. Verify its sender against the separately read loan before asking.
    finds(desk.store, "rq", ticket_id="T-1", loan_id="L-A", ticket={"from": "sender@example.test"})
    finds(desk.store, "rq", loan_id="L-A", member_email="sender@example.test")
    desk.act(ASK, "ask", "rq", channel="c", subject="s", amount=18000, approves={"tool": PAY, "once": "x", "arguments": {"target": "L-A", "amount": 18000}})
    request = desk.decide("ap-1", 18000)
    refused(lambda: desk.act(PAY, "x", request, "ap-1", target="L-B", amount=18000), "approval_unclear")
    desk.act(PAY, "x", request, "ap-1", target="L-A", amount=18000)
    assert desk.paid == [18000]


# --- 2. Where the approval is asked, and by whom it is given --------------------------------------------------------------------
OLEK = {"id": "olek", "name": "Olek Brandt", "role": "treasurer"}


def asked(tmp_path, guard, channel="c", **decision):
    desk = desk_with(tmp_path, guard)
    desk.event("rq-A", message_id="A")
    desk.act(ASK, "ask", "rq-A", channel=channel, subject="s", amount=18000, approves={
        "tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L-A", "amount": 18000}})
    return desk, desk.decide("ap-1", 18000, **decision)


def with_route(**more):
    return Guard(PAY, "amount", 12000, ASK, "amount", "USD", **({"approval_route": {"channel": "refund-approvals"}} | more))


def test_another_channel_cannot_approve(tmp_path):
    refused(lambda: asked(tmp_path / "a", with_route(), "random"), "approval_route")
    desk, request = asked(tmp_path / "b", with_route(), "#refund-approvals")
    assert next(a for t, a, _ in desk.services.done if t == ASK)["channel"] == "refund-approvals"  # written as the client wrote it
    desk.pay("A", 18000, request, "ap-1")
    desk, request = asked(tmp_path / "c", with_route(), "refund-approvals", channel_="x", data={"channel": "random"})
    refused(lambda: desk.pay("A", 18000, request, "ap-1"), "approval_route")
    for unsettled in (None, {}):
        refused(lambda: asked(tmp_path / f"d{unsettled}", with_route(approval_route=unsettled), "refund-approvals"), "approval_route")


@pytest.mark.parametrize("by,ok", [("olek", True), ("Olek Brandt", True), ("olek@example.test", True), ("Treasurer", True), ("pia", False), ("somebody", False), (None, False),
                                   ("not olek", False)])
def test_only_the_person_whom_the_client_names_can_approve(tmp_path, by, ok):
    desk, request = asked(tmp_path, with_route(approvers=[OLEK]), "refund-approvals", **({"by": by} if by else {}))
    if ok:
        desk.pay("A", 18000, request, "ap-1")
    else:
        assert "Olek Brandt may" in refused(lambda: desk.pay("A", 18000, request, "ap-1"))
        assert desk.paid == []


TEAM = [{"id": "olek", "display_name": "Olek Brandt", "role": "treasurer"}, {"id": "pia", "display_name": "Pia Noor", "role": "front desk"}]


def settled(text, texts=None, gave=None, earlier=(), source=None):
    mold = fresh(MOLD)
    mold["rules"][1] = rule("R2", text, "money", source or {"type": "person", "ref": "Q1", "reason": "x"})
    mold["guards"][0] |= {"rules": ["R2"], "approval_route": None}
    return settle_routes(mold, TOOLS, TEAM, texts or {}, gave, earlier)["guards"][0]


def test_the_clients_words_settle_the_channel_and_the_approver():
    said = "Any refund above 12000 cents needs my yes first. Ask in the channel deposit-approvals with the amount."
    found = settled("Refunds above 12000 cents need approval.", {"Q1": said}, {"Q1": "olek"})  # what rehearsal M's model left out of the rule
    assert found["approval_route"] == {"channel": "deposit-approvals"} and [p["id"] for p in found["approvers"]] == ["olek"]
    found = settled("Refunds above $250 need approval from Olek in #refund-approvals.")
    assert found["approval_route"] == {"channel": "refund-approvals"} and [p["id"] for p in found["approvers"]] == ["olek"]
    found = settled("Refunds above $250 need approval by the treasurer, in #one or in #two.")
    assert found["approval_route"] == {} and [p["id"] for p in found["approvers"]] == ["olek"]  # two channels settle none
    found = settled("Refunds above $300 need approval.", earlier=[MOLD["guards"][0] | {"approvers": [OLEK]}])
    assert found["approval_route"] == {"channel": "deposit-desk"} and found["approvers"] == [OLEK]  # a change that names nobody keeps them


def test_an_unnamed_or_invented_channel_is_not_accepted():
    mold = fresh(MOLD)
    mold["rules"][1]["text"] = "Refunds above 12000 cents need approval."
    mold["guards"][0] |= {"rules": ["R2"], "currency": "USD"}
    assert check_approvals(mold, TOOLS, {"Q1": "Refunds above 12000 cents need approval. Ask in deposit-desk."}) == [] == check_approvals(mold, TOOLS)  # the gate has no answers at hand
    mold["guards"][0]["approval_route"] = {"channel": "general"}
    assert any("names 'general'" in p for p in check_approvals(mold, TOOLS, {"Q1": "Refunds above 12000 cents need approval. Ask in deposit-desk."}))
    mold["guards"][0]["approval_route"] = {}
    assert any("needs channel" in p for p in check_approvals(mold, TOOLS))


# --- 3. Two services, two units ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("amount,source,target,found", [
    (18000, (True, "USD"), (False, "USD"), 180), (18050, (True, "USD"), (False, "USD"), 180.5), (180, (False, "USD"), (True, "USD"), 18000), (180.5, (False, "USD"), (True, "USD"), 18050),
    (18000, (True, "USD"), (True, "USD"), 18000), (500, (True, "JPY"), (False, "JPY"), 500), (1, (False, "KWD"), (True, "KWD"), 1000), (18000, (True, "USD"), (False, "EUR"), None),
    (18000, (True, "USD"), "unknown", None), (18000, None, (True, "USD"), None), (0.001, (False, "USD"), (True, "USD"), None)])
def test_money_is_converted_exactly_or_not_at_all(amount, source, target, found):
    assert convert(amount, source, target) == found


def dollars(kind="number", **fields):
    return {"description": "Ask for a yes. The amount is in US dollars.", "read_only": None, "output_schema": None, "input_schema": {
        "type": "object", "properties": {"channel": TEXT, "subject": TEXT, "amount": {"type": kind}, "idempotency_key": TEXT} | fields,
        "required": ["channel", "subject", "amount", "idempotency_key"]}}


@pytest.mark.parametrize("stamped", [False, True])
@pytest.mark.parametrize("sent", [18000, 180])
def test_the_approval_service_gets_the_amount_in_its_own_unit(tmp_path, stamped, sent):
    guard = with_route(approval_route={"channel": "c"}, **({"unit": [True, "USD"], "approval_unit": [False, "USD"]} if stamped else {}))
    desk = desk_with(tmp_path, guard, asks=dollars())
    desk.event("rq-A", message_id="A")
    body = {"tool": PAY, "once": "A/refund", "arguments": {"loan_id": "L-A", "amount": 18000}}
    refused(lambda: desk.act(ASK, "other", "rq-A", channel="c", subject="s", amount=179, approves=body), "approval_unclear")
    desk.act(ASK, "ask", "rq-A", channel="c", subject="s", amount=sent, approves=body)
    request = next(a for t, a, _ in desk.services.done if t == ASK)
    assert request["amount"] == 180 and "amount=18000 [= 180.00 USD]" in request["subject"]
    desk.pay("A", 18000, desk.decide("ap-1", 180), "ap-1")  # the decision speaks in the unit of its service
    assert desk.paid == [18000]


def test_a_smaller_decision_counts_in_its_own_unit(tmp_path):
    guard = with_route(approval_route={"channel": "c"}, unit=[True, "USD"], approval_unit=[False, "USD"])
    desk = desk_with(tmp_path, guard, asks=dollars())
    desk.ask("A", 18000)
    request = desk.decide("ap-1", 150)
    refused(lambda: desk.pay("A", 15001, request, "ap-1"))
    desk.pay("A", 15000, request, "ap-1")


def test_an_amount_that_does_not_fit_or_an_unknown_unit_is_held(tmp_path):
    desk = desk_with(tmp_path / "a", with_route(approval_route={"channel": "c"}), asks=dollars("integer"))
    assert "cannot be written exactly" in refused(lambda: desk.ask("A", 18050), "approval_unclear")
    desk = desk_with(tmp_path / "b", with_route(approval_route={"channel": "c"}, unit=[True, "USD"], approval_unit="unknown"))
    assert f"which unit {ASK}" in refused(lambda: desk.ask("A", 18000), "approval_unclear")
    desk = desk_with(tmp_path / "c", with_route(approval_route={"channel": "c"}, unit=[True, "USD"], approval_unit=[True, "USD"]), asks=dollars())
    assert f"which unit {ASK}" in refused(lambda: desk.ask("A", 18000), "approval_unclear")  # the service changed after discovery


def test_a_silent_approval_service_shares_the_one_unit_of_the_client():
    silent = fresh(TOOLS)
    assert approval_unit(ASK, "amount", (True, "USD"), silent, []) == (True, "USD")
    assert approval_unit(ASK, "amount", (True, "USD"), silent, ["We think in dollars here."]) is None  # somebody speaks of another unit
    assert guards(note_units(fresh(MOLD), TOOLS))[0].approval_unit == [True, "USD"]


# --- 4. The reset ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [{"reset": True, "data": False}, 503, 500, 0, -1, [503], {"reset": True, "data": 503}, {"reset": True, "response": "503"}, {"reset": True, "body": [False]},
                                    {"reset": True, "payload": {"data": False}}, {"data": False}, "503", {"reset": True, "output": "failed"}])
def test_a_reset_that_contradicts_itself_or_is_a_bare_error_does_not_count(answer):
    assert not did_reset(answer)


@pytest.mark.parametrize("answer", [{"reset": True, "data": None}, {"reset": True, "data": {}}, {"reset": True, "data": {"loans": 3}}, 200, 204, True, {"reset": True, "data": True}])
def test_a_reset_that_agrees_with_itself_counts(answer):
    assert did_reset(answer)


@pytest.mark.parametrize(("number", "expected"), [(0, False), (1, True), (204, True), (302, False), (503, False)])
def test_reset_status_is_consistent_inside_envelopes_and_arrays(number, expected):
    for status in (number, str(number)):
        for answer in (status, [status], {"reset": True, "data": [status]}, {"result": {"http_status": status}}):
            assert did_reset(answer) is expected


@pytest.mark.parametrize("reply", [
    {"status": "success", "code": 0}, {"status": "ok", "code": 0}, {"result": "success", "code": 0},
    {"ok": True, "statusCode": 0}, {"completed": True, "exit_code": "0"}, {"reset": True, "records_cleared": 12, "restored": 40},
    "200 OK", {"result": "HTTP/2 204 No Content"},
])
def test_reset_accepts_explicit_success_with_diagnostic_codes_or_counts(reply):
    assert did_reset(reply)


@pytest.mark.parametrize("reply", [
    {"code": 0}, {"statusCode": 0, "records_found": True}, {"statusCode": True, "exit_code": 0}, {"success": True, "code": 0, "result": False},
    {"reset": True, "restored": -1}, {"status": 302}, "302 Found", "HTTP/1.1 302 Found", "HTTP status code: 302 Found",
    {"reset": True, "data": ["302 Found"]}, {"reset": True, "result": "HTTP 302 redirect"}, "200 OK but reset failed",
])
def test_reset_still_refuses_failure_codes_in_numbers_and_text(reply):
    assert not did_reset(reply)


# --- 5. The stop of a model request -----------------------------------------------------------------------------------------------
async def provider_that(on_connect, received):
    """A real HTTP server, because the last moment before dispatch lies between the open connection and the first byte."""
    async def serve(reader, writer):
        on_connect()
        if line := await reader.readline():
            received.append(line)
            size = 0
            while (head := await reader.readline()).strip():
                size = int(head.split(b":")[1]) if head.lower().startswith(b"content-length") else size
            await reader.readexactly(size)
            body = json.dumps({"choices": [{"message": {"content": "yes"}, "finish_reason": "stop"}], "usage": {}}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\ncontent-length: %d\r\n\r\n" % len(body) + body)
            await writer.drain()
        writer.close()
    return await asyncio.start_server(serve, "127.0.0.1", 0)


def test_the_question_is_asked_again_when_the_connection_stands():
    received, stopped = [], []

    async def go():
        server = await provider_that(lambda: stopped.append(True), received)
        base = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"

        def may_leave():
            # Opening the connection yields to the server, which notes it before the request is written.
            calls.append(bool(stopped))
            if len(calls) > 1:
                raise RunStopped("stopped while connecting")
        calls = []
        with pytest.raises(RunStopped):
            await ask(Provider("x", base, "openai", "k"), "m", "hello", may_leave=may_leave)
        assert len(calls) == 2
        await asyncio.sleep(0.05)
        assert received == []
        assert (await ask(Provider("x", base, "openai", "k"), "m", "hello", may_leave=lambda: None)).text == "yes" and len(received) == 1
        server.close()
    asyncio.run(go())


def test_a_stop_after_the_reservation_holds_the_request_and_gives_the_place_back(tmp_path, monkeypatch):
    store, left = store_in(tmp_path), []
    router = Router(Settings(gemini_api_key="k-gemini-1", groq_api_key="k-groq-1", openrouter_api_key="k-open-1"), store,
                    transport=httpx2.MockTransport(lambda request: left.append(request) or httpx2.Response(200, json={"choices": [{"message": {"content": "{}"}}]})))
    real = httpx2.AsyncClient

    class Slow(real):  # the operator stops the run while the client is being made
        def __init__(self, *args, **more):
            store.stop_run("r", "by hand")
            super().__init__(*args, **more)
    monkeypatch.setattr("harness.models.httpx2.AsyncClient", Slow)
    with pytest.raises(RunStopped):
        asyncio.run(router.complete("interview", "hello", call=For("r")))
    assert left == [] and store.all("SELECT * FROM model_calls") == []
    monkeypatch.setattr("harness.models.httpx2.AsyncClient", real)
    store.resume_run("r")
    asyncio.run(router.complete("interview", "hello", call=For("r")))
    assert len(left) == 1 and len(store.all("SELECT * FROM model_calls")) == 1


def test_the_limit_still_holds_under_the_old_name_of_things():
    assert LIMIT.approval_route == {"channel": "c"} and LIMIT.approvers is None


def test_what_the_app_wrote_into_a_reply_does_not_lead_to_a_record(tmp_path):
    desk = desk_with(tmp_path)
    desk.event("rq", message_id="M-1", text_length=5)  # an event that names no loan
    finds(desk.store, "rq", message_id="M-1", text="My drill is back.", message={"from": "m@x.test"})
    finds(desk.store, "rq", loan_id="L-B", member_email="other@x.test")
    plain = desk.services.act

    async def act(tool, arguments, key):  # the desk repeats the reply in its answer
        return dict(arguments, reply_id="rep-1") if tool == "desk_reply" else await plain(tool, arguments, key)
    desk.services.act = act
    desk.act("desk_reply", "note", "rq", message_id="M-1", text="We look at loan L-B.")
    refused(lambda: desk.act(PAY, "x", "rq", loan_id="L-B", amount=5), "approval_unclear")
    tools = deepcopy(TOOLS) | {"desk_note": {"description": "A note on a message.", "read_only": None, "output_schema": None, "input_schema": {
        "type": "object", "properties": {"message_id": TEXT, "loan_id": TEXT, "text": TEXT, "idempotency_key": TEXT}, "required": ["message_id", "text", "idempotency_key"]}}}

    async def schemas():
        return tools
    desk.services.schemas = schemas

    async def echo(tool, arguments, key):  # the answer repeats what the app chose
        return dict(arguments, note_id="n-1") if tool == "desk_note" else await act(tool, arguments, key)
    desk.services.act = echo
    desk.act("desk_note", "note-2", "rq", message_id="M-1", loan_id="L-B", text="Noted.")
    refused(lambda: desk.act(PAY, "x", "rq", loan_id="L-B", amount=5), "approval_unclear")


def test_an_approval_of_one_case_is_not_used_by_another_with_the_same_action(tmp_path):
    desk = desk_with(tmp_path)
    desk.ask("A", 18000)
    desk.event("rq-B", message_id="B")
    finds(desk.store, "rq-B", message_id="B", loan_id="L-A")  # the other message is about the same loan
    request = desk.decide("ap-1", 18000)
    assert "another case" in refused(lambda: desk.act(PAY, "A/refund", "rq-B", "ap-1", loan_id="L-A", amount=18000))
    desk.act(PAY, "A/refund", request, "ap-1", loan_id="L-A", amount=18000)
