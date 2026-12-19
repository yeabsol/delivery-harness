"""Run 1 of 19 December never opened a real order, could not learn a new address, and expected amounts that no record showed."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

import test_pipeline as tp
from harness.apps import reader
from harness.checks import check_checks
from harness.discovery import Discovery, Findings
from harness.records import PRICE_QUESTION, action_facts, add_readings, amounts_text, ids_in, is_item_price
from harness.routing import For
from harness.world import WorldError, WorldUnavailable
from test_attempt_3_gate import MOLD, PAY, situation
from test_pipeline import store_in

TEXT = {"type": "string", "minLength": 1}


def service(*needed, key=False, **more):
    return {"description": "", "input_schema": {"type": "object", "properties": {n: TEXT for n in needed} | more | ({"idempotency_key": TEXT} if key else {}),
                                                "required": [*needed, *(["idempotency_key"] if key else [])]}}


TOOLS = {"helpdesk_get_ticket": service("ticket_id"), "orders_get": service("order_id"), "orders_search": service("customer"),
         "orders_update_address": service("order_id", "address", key=True), "boxes_skip": service("box_id", "week", key=True),
         "chat_post": service("channel", "text", key=True), "desk_merge": service("ticket_id", "into_ticket_id", key=True),
         "pay_refund": service("order_id", key=True, amount={"type": "integer"})}
ORDER = {"order_id": "ord-7", "customer": "cus-3", "total": 5400, "items": [{"meal": "soup", "price": 1250}]}


class Practice:
    def __init__(self, answers, order=ORDER):
        self.answers, self.order, self.asked, self.calls = answers, order, [], []

    async def call(self, name, arguments=None, idempotency_key=None):
        if name == "ask_person":
            self.asked.append((arguments["persona_id"], arguments["question"]))
            return {"answer": self.answers.get(arguments["persona_id"], "Ask me about the kitchen.")}
        self.calls.append((name, arguments))
        known = {"helpdesk_get_ticket": ("ticket_id", "tic-9", {"ticket_id": "tic-9", "order_id": "ord-7", "customer": "cus-3", "text": "No soup."}),
                 "orders_get": ("order_id", "ord-7", self.order), "orders_search": ("customer", "cus-3", {"order_ids": ["ord-7"]})}
        field, right, record = known[name]
        if arguments[field] != right:
            raise WorldError(f'{name}: {{"code": "unknown"}}')
        return record


def look_for_records(tmp_path, practice, view=None):
    store, order = store_in(tmp_path), {"order_id": "o-1", "run_id": "r", "product_id": "p", "request_text": "Build a desk."}
    found = Findings(tools=TOOLS, view=view or {"personas": [{"id": "rosa"}, {"id": "dan"}]})
    discovery = Discovery(store, None, practice, order, None, found, lambda f: None)
    return asyncio.run(discovery.find_records()), found


def test_one_ticket_id_from_a_person_opens_the_ticket_its_order_and_the_item_price(tmp_path):
    practice = Practice({"rosa": "Open ticket tic-9, it came in at 18:00 on 2026-03-08."})
    closed, found = look_for_records(tmp_path, practice)
    assert closed == [] and {s["tool"] for s in found.samples if "result" in s} == {"helpdesk_get_ticket", "orders_get", "orders_search"}
    assert [p for p, _ in practice.asked] == ["rosa", "dan"] and not any(q == PRICE_QUESTION for _, q in practice.asked)
    text = amounts_text(found.samples, TOOLS)
    assert "orders_get: total, items[].price" in text and "NOT SEEN" not in text
    assert not any(name in ("orders_update_address", "pay_refund") for name, _ in practice.calls)  # looking changes nothing


def test_an_id_in_the_brief_costs_no_question(tmp_path):
    practice = Practice({})
    closed, _ = look_for_records(tmp_path, practice, {"personas": [{"id": "rosa"}], "evidence": ["see tic-9"]})
    assert closed == [] and practice.asked == []


def test_a_record_without_an_item_price_says_so_and_the_people_are_asked(tmp_path):
    practice = Practice({"rosa": "tic-9"}, {"order_id": "ord-7", "customer": "cus-3", "total": 5400})
    _, found = look_for_records(tmp_path, practice)
    assert sum(q == PRICE_QUESTION for _, q in practice.asked) == 2
    assert "PRICE OF ONE ITEM WAS NOT SEEN" in amounts_text(found.samples, TOOLS)


@pytest.mark.parametrize("more", [{"delivery_fee": 300}, {"shipping_cost": 300}, {"service_rate": 5, "fee": 2}, {"price": 5400}, {"totalPrice": 5400},
                                  {"subscription_price": 5400}, {"fees": [{"cost": 100}]}, {"orders": [{"price": 5400}]}, {"items": [{"meal": "soup", "cost": 400}]}])
def test_no_fee_cost_or_price_of_a_whole_order_hides_that_the_item_price_was_not_seen(tmp_path, more):
    practice = Practice({"rosa": "tic-9"}, {"order_id": "ord-7", "customer": "cus-3", "total": 5400} | more)
    _, found = look_for_records(tmp_path, practice)
    assert "PRICE OF ONE ITEM WAS NOT SEEN" in amounts_text(found.samples, TOOLS)
    assert any(q == PRICE_QUESTION for _, q in practice.asked)


@pytest.mark.parametrize("path, right", [("items[].price", True), ("order.lines[].price_cents", True), ("items[].unitPrice", True), ("unit_amount", True), ("meal_price", True),
                                         ("price", False), ("order.price", False), ("items[].delivery_price", False), ("subscriptions[].price", False), ("total", False)])
def test_only_a_field_that_clearly_holds_it_counts_as_the_price_of_one_item(path, right):
    assert is_item_price(path) is right


def test_when_nobody_knows_an_id_the_unopened_services_are_named(tmp_path):
    closed, found = look_for_records(tmp_path, Practice({}))
    assert set(closed) == {"helpdesk_get_ticket", "orders_get", "orders_search"} and not found.samples


def test_an_outage_while_looking_for_records_does_not_hold_up_the_interview(tmp_path):
    class Down(Practice):
        async def call(self, name, arguments=None, idempotency_key=None):
            if name == "orders_get":
                raise WorldUnavailable("503")
            return await super().call(name, arguments, idempotency_key)
    closed, found = look_for_records(tmp_path, Down({"rosa": "tic-9"}))
    assert closed == ["orders_get"] and any(s["tool"] == "helpdesk_get_ticket" and "result" in s for s in found.samples)


def test_times_dates_and_amounts_are_no_ids():
    assert ids_in("At 18:00 on 2026-03-08, 48h before, EUR300.00, €300, 2026-W11, see ord-7, LP1042 and T-5.") == ["ord-7", "LP1042", "T-5"]


# --- facts that only the person can give -------------------------------------------------------------------------------------


def test_the_mold_asks_for_a_new_address_and_keeps_a_question_that_it_has():
    assert action_facts(TOOLS) == {"orders_update_address": {"address": "address"}, "boxes_skip": {"week": "week"}}
    found = add_readings({"readings": [{"name": "new_address", "type": "text", "question": "Which?"}]}, TOOLS)["readings"]
    assert [r["name"] for r in found] == ["new_address", "week"]
    pause = TOOLS | {"boxes_pause": service("box_id", "until_week", key=True)}
    assert {"week", "until_week"} <= {r["name"] for r in add_readings({"readings": []}, pause)["readings"]}


def test_the_reader_gives_an_address_only_as_the_message_states_it(tmp_path):
    mold = add_readings({"readings": []}, {"orders_update_address": TOOLS["orders_update_address"]})

    class Model:
        def __init__(self, answer):
            self.answer = answer

        async def complete_json(self, stage, prompt, check, **_):
            return check({"address": self.answer})

    def read(answer, text):
        store = SimpleNamespace(get_state=lambda *a: None, put_state=lambda *a: None)
        return asyncio.run(reader(Model(answer), store, mold)(text, None, For(product_id="p")))["address"]
    assert read("12 Oak Road, Cork", "Please send it to 12 Oak  Road, Cork from now on.") == "12 Oak Road, Cork"
    assert read("99 Invented Lane", "Please change my address.") is None


def proposal(reading, args):
    mold = deepcopy(MOLD) | {"readings": add_readings({"readings": []}, {"orders_update_address": TOOLS["orders_update_address"]})["readings"]}
    mold["rules"] = [{"id": "R9", "kind": "operation", "text": "A new address in a message is entered in the order.", "source": {"type": "person", "ref": "Q1"}}]
    mold["guards"], mold["order"] = [], ["R9"]
    check = {"title": "move", "rules": ["R9"], "world": [], "reading": reading, "deliveries": [{"kind": mold["events"][0]["kind"], "payload": {},
             "now": "2027-01-10T12:00:00+00:00"}], "expect": {"calls": [{"tool": "orders_update_address", "args": args}]}}
    return check_checks({"checks": [check]}, rule_ids={"R9"}, about="R9", mold=mold, tools={"orders_update_address": TOOLS["orders_update_address"]}, samples=[])


def test_a_check_that_expects_an_address_has_to_state_and_compare_it():
    with pytest.raises(ValueError, match="only the person's text can give"):
        proposal({}, {"order_id": "ord-7"})
    checked, = proposal({"address": "12 Oak Road"}, {"order_id": "ord-7", "address": "12 Oak Road"})
    assert checked["expect"]["calls"][0]["args"]["address"] == "12 Oak Road"


# --- amounts -------------------------------------------------------------------------------------------------------------------


def judged(amount, record, rules=("R2",)):
    check = situation("amount", list(rules), record, [(PAY, {"amount": amount})])
    return check_checks({"checks": [check]}, rule_ids={r["id"] for r in MOLD["rules"]}, about=rules[0], mold=MOLD, tools=tp.TOOLS, samples=[])


@pytest.mark.parametrize("amount,seen", [(5000, True), (4321, False), ("=5000-2*500", True), ("=4321", False), ("=5000-1234", False), (12000, False)])
def test_an_expected_amount_has_to_come_from_the_records(amount, seen):
    record = {"deposit": 5000}
    if seen:
        assert judged(amount, record, ("R1",))
    else:
        with pytest.raises(ValueError, match="no record, event or rule of this check shows"):
            judged(amount, record, ("R1",))


def test_the_approval_limit_is_a_price_only_where_a_record_shows_it():
    assert judged(12000, {"deposit": 12000}, ("R1",))
