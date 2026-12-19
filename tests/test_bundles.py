"""Track A: bundles, variants, templates and validation, on a client that has nothing to do with loans.

The shop below sells coffee. Its customers have tickets, orders, a payment id and a subscription. Nothing in the harness knows
these names: the bundles come from the tool schemas, the events of the mold and the values that records share.
"""

import asyncio
import json
from copy import deepcopy

import pytest

from harness.bundles import BundleError, build_bundles, id_names, paid, render, resolve, scalars, vary
from harness.checks import StandIn, check_checks
from harness.templates import essential, make_check, uncovered

READ, REFUND, ASK, STATUS = "shop_get_ticket", "shop_refund_payment", "shop_request_approval", "shop_set_ticket_status"


def tool(required, *others, changes=False, enum=None):
    fields = {name: {"type": "integer" if name == "amount" else "string"} for name in [*required, *others]}
    if enum:
        fields["status"] = {"type": "string", "enum": enum}
    if changes:
        fields["idempotency_key"] = {"type": "string"}
    return {"description": "d", "input_schema": {"required": [*required, *(["idempotency_key"] if changes else [])], "properties": fields},
            "output_schema": None, "read_only": None}


TOOLS = {
    READ: tool(["ticket_id"]), "shop_get_order": tool(["order_id"]), "shop_find_orders": tool(["customer_email"]),
    "shop_get_subscription": tool(["subscription_id"]), "shop_get_policy": tool([]), "shop_get_note": tool(["note_id"]),
    REFUND: tool(["payment_id", "amount"], changes=True), ASK: tool(["amount"], changes=True),
    STATUS: tool(["ticket_id", "status"], changes=True, enum=["open", "solved", "with_staff"]),
}


def order(order_id, email, payment, total, **more):
    return {"order_id": order_id, "customer_email": email, "payment_id": payment, "total": total, "delivered_on": "2027-02-20",
            "gift": False, "part_missing": False} | more


O1, O2, O3 = (order("O-7001", "dana@example.test", "PAY-9", 4800), order("O-7002", "dana@example.test", "PAY-10", 2500, gift=True),
              order("O-7100", "eli@example.test", "PAY-12", 9000))


def sample(name, arguments, result):
    return {"tool": name, "arguments": arguments, "result": result}


SAMPLES = [
    sample(READ, {"ticket_id": "T-501"}, {"ticket_id": "T-501", "from": "dana@example.test", "status": "open",
                                          "text": "My order O-7001 arrived with a missing part, please refund me."}),
    sample(READ, {"ticket_id": "T-502"}, {"ticket_id": "T-502", "from": "eli@example.test", "status": "open",
                                          "text": "Please cancel my subscription S-88 before the next charge."}),
    sample("shop_get_order", {"order_id": "O-7001"}, O1), sample("shop_get_order", {"order_id": "O-7002"}, O2),
    sample("shop_find_orders", {"customer_email": "dana@example.test"}, {"orders": [deepcopy(O1), deepcopy(O2)]}),
    sample("shop_get_order", {"order_id": "O-7100"}, O3),
    sample("shop_get_subscription", {"subscription_id": "S-88"},
           {"subscription_id": "S-88", "customer_email": "eli@example.test", "price": 1500, "next_charge_on": "2027-03-15", "active": True}),
    sample("shop_get_policy", {}, {"policy": "Refund within 30 days of delivery. Sign every answer with: Marlow Support"}),
]


def rule(name, text, kind="money"):
    return {"id": name, "kind": kind, "text": text, "source": {"type": "person", "ref": "Q1", "reason": "said so"}}


MOLD = {
    "purpose": "Refunds.", "success": [], "precedence": [], "order": ["M1", "M2", "M3"], "open_points": [], "decisions": [],
    "events": [{"kind": "ticket.created", "payload": {"ticket_id": "id of the ticket"}},
               {"kind": "approval.decided", "payload": {"approval_id": "x", "decision": "d", "amount": 1, "by": "b"}}],
    "rules": [rule("M1", "Refund the whole order if a part is missing."), rule("M2", "Above 5000 cents a refund needs approval."),
              rule("M3", "When everything is done, set the ticket to solved.", "decision")],
    "readings": [{"name": "part_missing", "type": "yes_no", "question": "Is a part missing?"}],
    "services": [{"tool": "shop_get_order", "use": "the order"}],
    "guards": [{"tool": REFUND, "amount_field": "amount", "limit": 5000, "approval_tool": ASK, "approval_amount_field": "amount",
                "rules": ["M2"]}]}


@pytest.fixture(scope="module")
def found():
    return build_bundles(TOOLS, SAMPLES, MOLD)


def make(template, found, about="M1"):
    return make_check(template, bundles=found, mold=MOLD, tools=TOOLS, samples=SAMPLES, about=about)


def tpl(**more):
    base = {"title": "missing part", "bundle": "B1", "rules": ["M1"], "reading": {"part_missing": True},
            "deliveries": [{"now": "2027-03-10T12:00:00+00:00"}],
            "expect": {"calls": [{"tool": REFUND, "args": {"payment_id": "{shop_get_order.payment_id}", "amount": "={shop_get_order.total}"}, "event": 1},
                                 {"tool": STATUS, "args": {"ticket_id": "{shop_get_ticket.ticket_id}", "status": "solved"}, "event": 1}],
               "never": [], "status": "handled"}}
    return base | more


# --- bundles ------------------------------------------------------------------------------------------------------------


def test_bundles_hold_one_customer_and_only_their_own_records(found):
    assert [b.id for b in found.bundles] == ["B1", "B2"] and not found.refused
    dana, eli = found.bundles
    assert dana.payload == {"ticket_id": "T-501"} and dana.kinds == ["ticket.created"]
    assert [(u.slot, u.role) for u in dana.units] == [
        (READ, "anchor"), ("shop_get_order", "owned"), ("shop_get_order_2", "owned"), ("shop_find_orders", "owned"),
        ("shop_get_policy", "shared")]
    owners = {v for u in dana.mine for p, v in scalars(u.result)
              if isinstance(v, str) and v.endswith("@example.test")}
    assert owners == {"dana@example.test"}  # nothing of eli's
    assert [u.slot for u in eli.mine] == [READ, "shop_get_order", "shop_get_subscription"]
    assert "O-7001" not in json.dumps([u.result for u in eli.mine]) and "dana" not in json.dumps([u.result for u in eli.mine])
    # The shared reference record is the same everywhere and is never somebody's data.
    assert dana.unit("shop_get_policy").role == eli.unit("shop_get_policy").role == "shared"


def test_the_join_uses_the_schemas_and_the_values_not_the_names():
    """The same shop with every field renamed: the bundles are the same, because nothing is spelled in the harness."""
    rename = {"ticket_id": "case_ref", "order_id": "basket_no", "customer_email": "buyer_mail", "from": "writer", "payment_id": "charge_ref"}

    def swap(value):
        if isinstance(value, dict):
            return {rename.get(k, k): swap(v) for k, v in value.items()}
        return [swap(v) for v in value] if isinstance(value, list) else value
    tools = {n: {**t, "input_schema": {**t["input_schema"], "required": [rename.get(r, r) for r in t["input_schema"]["required"]],
                "properties": {rename.get(k, k): v for k, v in t["input_schema"]["properties"].items()}}} for n, t in TOOLS.items()}
    mold = swap(deepcopy(MOLD))
    samples = [sample(s["tool"], swap(s["arguments"]), swap(s["result"])) for s in SAMPLES]
    renamed = build_bundles(tools, samples, mold)
    assert [[u.slot for u in b.units] for b in renamed.bundles] == [[u.slot for u in b.units] for b in build_bundles(TOOLS, SAMPLES, MOLD).bundles]
    assert renamed.bundles[0].payload == {"case_ref": "T-501"}


def test_a_record_that_two_unrelated_senders_could_own_is_refused_for_both():
    claimed = SAMPLES + [sample("shop_get_note", {"note_id": "N-1"},
                                {"note_id": "N-1", "text": "Both O-7001 and O-7100 were packed together in one box."})]
    result = build_bundles(TOOLS, claimed, MOLD)
    assert all("shop_get_note" not in [u.slot for u in b.mine] for b in result.bundles)
    assert any("could belong to" in r["reason"] and "shop_get_note" in r["records"] for r in result.refused)


def test_records_of_another_owner_are_not_joined_by_a_mention():
    """Eli's ticket mentions Dana's order: the order stays Dana's, and Eli's bundle does not take it."""
    samples = deepcopy(SAMPLES)
    samples[1]["result"]["text"] = "Please refund my order O-7001 and cancel subscription S-88."
    result = build_bundles(TOOLS, samples, MOLD)
    eli = result.bundles[1]
    assert "O-7001" not in json.dumps([u.result for u in eli.mine if u.role != "anchor"])  # only the mention, never the record
    assert [u.slot for u in eli.mine] == [READ, "shop_get_order", "shop_get_subscription"]
    assert any("belongs to" in r["reason"] for r in result.refused)


def test_a_stale_copy_of_a_record_is_made_to_agree_with_the_lookup_by_its_own_id():
    samples = deepcopy(SAMPLES)
    samples[4]["result"]["orders"][0]["total"] = 4900  # the list says 4900, the lookup 4800
    result = build_bundles(TOOLS, samples, MOLD)
    assert [b.id for b in result.bundles] == ["B1", "B2"] and not result.refused
    assert result.bundles[0].unit("shop_find_orders").result["orders"][0]["total"] == 4800
    assert result.reconciled == ["B1: order_id o-7001: total was 4900 in shop_find_orders, it is 4800 in shop_get_order"]


def test_copies_of_equal_standing_that_disagree_refuse_the_bundle():
    samples = deepcopy(SAMPLES)
    samples.append(sample("shop_get_order", {"order_id": "O-7001", "view": "full"}, {**O1, "total": 4900}))
    result = build_bundles(TOOLS, samples, MOLD)
    assert [b.id for b in result.bundles] == ["B2"] and "total = 4800" in result.refused[0]["reason"]


# --- variants ------------------------------------------------------------------------------------------------------------


def test_a_variant_changes_one_field_in_every_copy_and_keeps_every_id(found):
    names = id_names(TOOLS, MOLD)
    bundle = found.bundles[0]
    varied, changes = vary(bundle, [{"record": "shop_get_order", "field": "delivered_on", "op": "shift_days", "by": -31},
                                    {"record": "shop_get_order", "field": "part_missing", "op": "set_flag", "value": True}],
                           SAMPLES, TOOLS, names)
    assert changes == [{"record": "shop_get_order", "field": "delivered_on", "op": "shift_days", "from": "2027-02-20", "to": "2027-01-20",
                        "copies": 2, "by": -31},
                       {"record": "shop_get_order", "field": "part_missing", "op": "set_flag", "from": False, "to": True, "copies": 2}]
    listed = varied.unit("shop_find_orders").result["orders"]
    assert listed[0]["delivered_on"] == "2027-01-20" and listed[0]["part_missing"] is True  # the same order, in the list
    assert listed[1] == O2  # the other order of the same customer is not touched
    assert [u.args for u in varied.units] == [u.args for u in bundle.units]
    assert bundle.unit("shop_get_order").result["delivered_on"] == "2027-02-20"  # the discovery sample itself is never changed


@pytest.mark.parametrize("step, problem", [
    ({"record": "shop_get_order", "field": "order_id", "op": "clear"}, "every id stays as it is"),
    ({"record": "shop_get_order", "field": "customer_email", "op": "clear"}, "every id stays as it is"),
    ({"record": "shop_get_order", "field": "payment_id", "op": "clear"}, "every id stays as it is"),
    ({"record": "shop_get_policy", "field": "policy", "op": "clear"}, "not a record of the sender"),
    ({"record": "nobody", "field": "total", "op": "clear"}, "not a record of the sender"),
    ({"record": "shop_get_order", "field": "colour", "op": "clear"}, "has no field 'colour'"),
    ({"record": "shop_get_order", "field": "delivered_on", "op": "shift_days", "by": 0}, "whole number of days"),
    ({"record": "shop_get_order", "field": "delivered_on", "op": "shift_days", "by": 4000}, "whole number of days"),
    ({"record": "shop_get_order", "field": "total", "op": "shift_days", "by": 3}, "needs a date"),
    ({"record": "shop_get_order", "field": "total", "op": "shift_amount", "by": -4800}, "not positive"),
    ({"record": "shop_get_order", "field": "gift", "op": "set_flag", "value": "yes"}, "set_flag needs"),
    ({"record": "shop_get_order", "field": "delivered_on", "op": "teleport"}, "op must be one of"),
    ({"record": "shop_get_order", "field": "gift", "op": "set_seen", "value": True}, "set_seen needs"),
])
def test_a_variant_that_would_change_an_id_or_make_no_sense_is_refused_with_its_reason(found, step, problem):
    with pytest.raises(BundleError, match=problem):
        vary(found.bundles[0], [step], SAMPLES, TOOLS, id_names(TOOLS, MOLD))


def test_a_missing_part_is_a_cleared_field_and_an_amount_can_move(found):
    names = id_names(TOOLS, MOLD)
    varied, changes = vary(found.bundles[0], [{"record": "shop_get_order", "field": "delivered_on", "op": "clear"},
                                              {"record": "shop_get_order", "field": "total", "op": "shift_amount", "by": 300}],
                           SAMPLES, TOOLS, names)
    assert varied.unit("shop_get_order").result["delivered_on"] is None and varied.unit("shop_get_order").result["total"] == 5100
    assert changes[1]["from"] == 4800 and changes[1]["to"] == 5100 and paid(varied) == 5100


# --- placeholders and the checks of a template -----------------------------------------------------------------------------


def test_placeholders_resolve_inside_the_bundle_and_only_to_one_value(found):
    dana = found.bundles[0]
    assert resolve(dana, "shop_get_order.payment_id") == "PAY-9" and resolve(dana, "ticket_id") == "T-501"
    assert render("refund {shop_get_order_2.order_id} to {from}", dana) == "refund O-7002 to dana@example.test"
    assert render("{shop_get_order.total}", dana) == 4800  # a placeholder alone keeps its type
    with pytest.raises(BundleError, match="ambiguous.*shop_get_order.order_id.*shop_get_order_2.order_id"):
        resolve(dana, "order_id")
    with pytest.raises(BundleError, match="no record of the sender in bundle B1 has a field 'subscription_id'"):
        resolve(dana, "subscription_id")  # Eli's subscription is not Dana's
    with pytest.raises(BundleError, match="shared reference data"):
        resolve(dana, "shop_get_policy.policy")


def test_a_template_becomes_a_test_whose_every_value_comes_from_one_bundle(found):
    check = make(tpl(), found)
    assert check["bundle"] == "B1" and check["variants"] == []
    assert check["deliveries"][0]["payload"] == {"ticket_id": "T-501"} and check["deliveries"][0]["kind"] == "ticket.created"
    calls = check["expect"]["calls"]
    assert calls[0]["args"] == {"payment_id": "PAY-9", "amount": 4800} and calls[1]["args"]["ticket_id"] == "T-501"
    assert [w["tool"] for w in check["world"]][:2] == [READ, "shop_get_order"]
    ok = check_checks({"checks": [check]}, rule_ids={"M1", "M2", "M3"}, about="M1", mold=MOLD, tools=TOOLS, samples=SAMPLES)
    assert ok[0]["world"] == check["world"]  # the validator of the old examiner agrees with it


def test_a_message_and_a_variant_change_the_anchor_and_the_copies_together(found):
    check = make(tpl(message="Order {shop_get_order.order_id} came on time but a part is missing. Refund please.",
                     vary=[{"record": "shop_get_order", "field": "part_missing", "op": "set_flag", "value": True}]), found)
    anchor = check["world"][0]["result"]
    assert anchor["text"] == "Order O-7001 came on time but a part is missing. Refund please." and anchor["from"] == "dana@example.test"
    assert check["world"][1]["result"]["part_missing"] is True and check["variants"][0]["copies"] == 2


@pytest.mark.parametrize("change, problem", [
    (dict(bundle="B9"), "must be one of"),
    (dict(rules=["M1", "M9"]), "the cited rule M9 does not exist"),
    (dict(message="Please refund O-7001"), "you wrote the record value 'o-7001' yourself"),
    (dict(reading={"part_missing": "dana@example.test"}), "you wrote the record value 'dana@example.test' yourself"),
    (dict(message="Order {order_id}"), "ambiguous"),
    (dict(message="Order {shop_get_subscription.subscription_id}"), "no record 'shop_get_subscription'"),
    (dict(message="{shop_get_order.nothing}"), "has no field 'nothing'"),
    (dict(message="{shop_get_policy.policy}"), "shared reference data"),
    (dict(vary=[{"record": "shop_get_order", "field": "order_id", "op": "clear"}]), "every id stays as it is"),
])
def test_a_template_is_refused_with_the_exact_reason(found, change, problem):
    with pytest.raises(BundleError, match=problem):
        make(tpl(**change), found)


def test_an_amount_is_positive_and_never_more_than_was_paid(found):
    def refund(amount):
        calls = [{"tool": REFUND, "args": {"payment_id": "{shop_get_order.payment_id}", "amount": amount}, "event": 1}]
        return tpl(expect={"calls": calls, "never": [], "status": "handled"})
    assert make(refund("={shop_get_order.total}-800"), found)["expect"]["calls"][0]["args"]["amount"] == 4000
    with pytest.raises(BundleError, match="above the 4800 that the sender paid"):
        make(refund("={shop_get_order.total}+1"), found)
    with pytest.raises(BundleError, match="is not positive"):
        make(refund("={shop_get_order.total}-4800"), found)
    with pytest.raises(BundleError, match="must be a number or a sum"):
        make(refund("everything"), found)


def test_a_status_that_the_client_asked_for_cannot_be_forbidden_everywhere(found):
    forbidden = tpl(expect={"calls": [], "never": [STATUS], "status": "handled"})
    with pytest.raises(BundleError, match="shop_set_ticket_status cannot be forbidden at every event: M3 asks"):
        make(forbidden, found)


def test_the_first_event_is_the_one_of_the_bundle_and_later_ones_need_their_own_data(found):
    with pytest.raises(BundleError, match="leave its payload to the harness"):
        make(tpl(deliveries=[{"payload": {"ticket_id": "T-502"}}]), found)
    with pytest.raises(BundleError, match="event 2 needs a kind and a payload"):
        make(tpl(deliveries=[{}, {"now": "2027-03-10T13:00:00+00:00"}]), found)
    two = make(tpl(deliveries=[{}, {"kind": "approval.decided", "now": "2027-03-10T13:00:00+00:00",
                                    "payload": {"approval_id": "$approval_1", "decision": "approved", "amount": "={shop_get_order.total}",
                                                "by": "x", "event_id": "ev-1"}}]), found)
    assert two["deliveries"][1]["payload"]["amount"] == 4800


# --- what a rule needs ---------------------------------------------------------------------------------------------------------


def test_essential_behaviours_are_the_rule_itself_and_the_approval_of_its_guard():
    assert essential(MOLD, "M1") == ["applies"]
    assert essential(MOLD, "M2") == ["applies", f"request {ASK}", f"{ASK} decision approved", f"{ASK} decision rejected"]


def test_a_rule_is_uncovered_until_a_valid_test_shows_each_essential_behaviour(found):
    one = make(tpl(rules=["M1", "M3"]), found)
    assert uncovered(MOLD, TOOLS, {"M1": [one]}) == {
        "M2": ["applies", f"request {ASK}", f"{ASK} decision approved", f"{ASK} decision rejected"]}

def test_owner_lookup_is_projected_only_from_that_bundles_records(found):
    check = make(tpl(bundle="B2", vary=[{"record": "shop_get_order", "field": "total", "op": "shift_amount", "by": -500}]), found)
    lookup = StandIn(check, TOOLS, SAMPLES, MOLD)
    projected = asyncio.run(lookup.look("shop_find_orders", {"customer_email": "eli@example.test"}))
    assert projected == {"orders": [O3 | {"total": 8500}]}
    assert not lookup.missing
    assert O3["total"] == 9000


def test_owner_lookup_with_conflicting_shape_is_not_projected():
    samples = [*SAMPLES, sample("shop_find_orders", {"customer_email": "nobody@example.test"}, {"order": O1})]
    bundles = build_bundles(TOOLS, samples, MOLD)
    check = make_check(tpl(bundle="B2"), bundles=bundles, mold=MOLD, tools=TOOLS, samples=samples, about="M1")
    assert not any(item["tool"] == "shop_find_orders" and item["args"] == {"customer_email": "eli@example.test"}
                   for item in check["world"])


def test_template_keeps_numeric_amounts_in_calls_and_approval_deliveries(found):
    events = [{}, {"kind": "approval.decided", "payload": {
        "approval_id": "$approval_1", "decision": "approved", "amount": " 4001 ", "by": "reviewer",
    }}]
    calls = {"calls": [{"tool": REFUND, "args": {"payment_id": "{shop_get_order.payment_id}", "amount": "4001"}, "event": 2}]}
    check = make(tpl(deliveries=events, expect=calls), found)
    assert type(check["deliveries"][1]["payload"]["amount"]) is int
    assert type(check["expect"]["calls"][0]["args"]["amount"]) is int
    assert check["deliveries"][1]["payload"]["amount"] == check["expect"]["calls"][0]["args"]["amount"] == 4001
