"""What left R1, R3 and R5 of the recorded Larkspur order without a valid check, and failed checks that nobody could review."""

import asyncio
import json


import pytest
import test_pipeline as tp
from test_pipeline import MOLD, PAY, STATUS, RehearsalWorld, ScriptedBuilder, ScriptedModels, broken, build, fresh, linux, router_on, situation, store_in

from harness.approvals import drop_unfounded, settle_limits, settle_routes
from harness.checks import StandIn
from harness.consent import currency_in
from harness.examiner import CheckDoubted, Examiner
from harness.gateway import Refusal
from harness.mold import check_mold, guards
from harness.models import ModelError
from harness.routing import For
from harness.templates import approval_siblings, complete_approval, tidy, uncovered

WHOLE, TEXT = {"type": "integer", "description": "Minor units."}, {"type": "string"}


def tool(*needed, key=True, **fields):
    return {"description": "x", "output_schema": None, "read_only": None, "input_schema": {
        "type": "object", "properties": fields | ({"idempotency_key": TEXT} if key else {}), "required": [*needed]}}


TOOLS = {"payments_refund": tool("order_id", "amount", order_id=TEXT, amount=WHOLE), "payments_issue_credit": tool("order_id", "amount", order_id=TEXT, amount=WHOLE),
         "subscription_skip": tool("subscription_id", subscription_id=TEXT), "chat_request_approval": tool("channel", "amount", channel=TEXT, amount=WHOLE, reason=TEXT)}
TEAM = [{"id": "aoife", "display_name": "Aoife · Accounts", "role": "accounts"}, {"id": "tomas", "display_name": "Tomás · Office accounts", "role": "account-manager"}]
SAID = {"Q1": "Missing items are refunded to the card.", "Q3": "Refunds of €300.00 or more need my approval in #accounts before money moves."}


def slipped(**guard):
    """The mold as the model wrote it: "above 300" for a client who said "300 or more"."""
    return {"rules": [tp.rule("R1", "Refunds above 30000 minor units need approval from Aoife in #accounts before money moves.", "money", {"type": "person", "ref": "Q3", "reason": "x"}),
                      tp.rule("R5", "Changes after the cutoff apply to the following week.", "operation")], "events": [], "open_points": [],
            "guards": [{"tool": "payments_refund", "amount_field": "amount", "limit": 30000, "approval_tool": "chat_request_approval", "approval_amount_field": "amount",
                        "approval_route": {"channel": "accounts"}, "currency": "EUR", "per": None, "rules": ["R1"]} | guard]}


@pytest.mark.parametrize("guard", [{}, {"limit": None, "held": "the limit 30000 is not stated"}])
def test_the_clients_own_words_settle_a_limit_that_the_model_misquoted(guard):
    found = settle_limits(slipped(**guard), TOOLS, SAID, {"Q1": "aoife", "Q3": "aoife"}, TEAM)
    assert found["guards"][0]["limit"] == 29999 and found["guards"][0]["currency"] == "EUR" and "held" not in found["guards"][0]
    assert found["rules"][0]["text"] == "Refunds of €300.00 or more need Aoife's approval in #accounts before money moves."
    assert [p["id"] for p in found["guards"][0]["approvers"]] == ["aoife"]


def test_the_name_of_the_channel_makes_nobody_an_approver():
    """#accounts is where Aoife is asked. Tomás of the office accounts may not say yes for her."""
    found = settle_routes(slipped(), TOOLS, TEAM, SAID, {"Q3": "aoife"})
    assert [p["id"] for p in found["guards"][0]["approvers"]] == ["aoife"]


@pytest.mark.parametrize("more", [{"Q4": "Refunds of €500.00 or more need my approval."}, {"Q4": "Every refund to a new card needs my approval."}])
def test_two_terms_of_the_client_settle_nothing(more):
    mold = slipped(limit=None, held="x")
    assert settle_limits(mold, TOOLS, SAID | more, {}, TEAM) == mold


def test_a_credit_without_terms_stays_held():
    mold = slipped(tool="payments_issue_credit", limit=None)
    assert settle_limits(mold, TOOLS, SAID, {}, TEAM) == mold and drop_unfounded(mold, TOOLS) == mold


def test_an_invented_guard_on_a_service_without_money_becomes_an_open_point():
    mold = slipped()
    mold["guards"].append({"tool": "subscription_skip", "amount_field": None, "limit": None, "approval_tool": None, "rules": ["R5"]})
    found = drop_unfounded(mold, TOOLS)
    assert [g["tool"] for g in found["guards"]] == ["payments_refund"] and "subscription_skip" in found["open_points"][0]
    mold["rules"][1]["text"] = "A skip needs approval from Aoife."  # now the client asks for it
    assert drop_unfounded(mold, TOOLS) == mold


def test_the_signs_of_the_currencies_are_read():
    assert currency_in({"currency": "€"}) == "EUR" and currency_in({"currency": "£"}) == "GBP"


def held():
    mold = check_mold(fresh(MOLD), tp.TOOLS, {1}, set())
    mold["guards"][0] |= {"limit": None, "rules": ["R2"]}
    return mold


def test_the_steps_that_the_mold_demands_are_added_and_both_decisions_are_covered():
    mold, paid = held(), situation("due", ["R2"], {}, [(PAY, {"amount": "=5000"})])
    done = complete_approval(paid, mold)
    assert [(c["tool"], c["event"]) for c in done["expect"]["calls"]] == [("chat_request_approval", 1), (PAY, 2)]
    assert done["deliveries"][1]["payload"]["decision"] == "approved" and len(paid["deliveries"]) == 1
    asked = fresh(paid)
    asked["expect"]["calls"].insert(0, {"tool": "chat_request_approval", "args": {"amount": 5000}})
    assert [(c["tool"], c["event"]) for c in complete_approval(asked, mold)["expect"]["calls"]] == [("chat_request_approval", 1), (PAY, 2)]  # only the decision was forgotten
    examiner = Examiner(None, mold, tp.TOOLS, [], False)
    good = examiner._with_both_decisions(examiner._check({"checks": [done]}, "R2"), "R2", [])
    assert "R2" not in uncovered(mold, tp.TOOLS, {"R2": good})
    refused = next(c for c in good if c["title"].endswith("rejected"))
    assert refused["expect"]["never"] == [PAY] and [c["tool"] for c in refused["expect"]["calls"]] == ["chat_request_approval"]
    within = fresh(MOLD)
    assert complete_approval(paid, within) == paid and guards(within)[0].limit == 12000 and approval_siblings(paid | {"rules": ["R1"]}, within) == []


def test_what_the_harness_knows_itself_costs_no_answer_of_the_examiner():
    check = situation("due", ["R2"], {"deposit": 20000}, [("chat_request_approval", {"amount": 20000, "channel": "#deposit-desk", "reason": "late"})])
    check["world"].append({"tool": "chat_request_approval", "args": {}, "result": {"approval_id": "x"}})
    done = tidy(check, MOLD, tp.TOOLS)
    assert done["expect"]["calls"][0]["args"] == {"amount": 20000, "channel": "deposit-desk"} and len(done["world"]) == 2


def test_the_examiner_is_told_that_an_amount_has_to_stand_in_the_records():
    assert "no app can know" in Examiner(None, MOLD, tp.TOOLS, [], False)._duties()[0]


def test_only_a_record_of_the_check_needs_a_fixture():
    samples = [{"tool": "cutoffs", "arguments": {}, "result": {"tue": "sun 18:00"}}]
    world = StandIn(situation("x", ["R1"], {}, []), {}, samples, MOLD)
    assert asyncio.run(world.look("cutoffs", {})) == {"tue": "sun 18:00"}
    for arguments in ({"loan_id": "none"}, {"member_email": "a@example.test"}):
        with pytest.raises(Refusal):
            asyncio.run(world.look("loans_find", arguments))
    assert world.missing == ['loans_find({"member_email": "a@example.test"})']


class Answers:
    def __init__(self, *values):
        self.values, self.prompts = list(values), []

    async def complete_json(self, stage, prompt, check, *, tries=3, **_):
        self.prompts.append(prompt)
        for value in self.values[:tries]:
            try:
                if isinstance(value, str):
                    raise ValueError(value)
                return check(fresh(value))
            except ValueError:
                pass
        raise ModelError("no usable answer")

    def candidates(self, stage):
        return []


def test_a_valid_check_survives_a_cut_off_answer_and_its_invalid_neighbour():
    good, bad = tp.CHECKS["R1"][0], situation("bad", ["R1"], {}, [("no_such_tool", {})])
    router = Answers("cut off", {"checks": [good, bad]}, "cut off", "cut off")
    examiner = Examiner(router, check_mold(fresh(MOLD), tp.TOOLS, {1}, set()), tp.TOOLS, [], False)
    found = asyncio.run(examiner.write(MOLD["rules"][0], For()))
    assert [c["title"] for c in found] == ["on time"]
    assert "An amount above 12000" in router.prompts[0] and 'loans_refund_deposit' in router.prompts[0]


def test_a_review_that_doubts_its_check_is_told_apart_from_an_outage():
    check, mold = fresh(tp.CHECKS["R1"][0]) | {"id": "R1-1"}, check_mold(fresh(MOLD), tp.TOOLS, {1}, set())
    result = tp.Result("R1-1", ["R1"], "plain", False)
    with pytest.raises(CheckDoubted):
        asyncio.run(Examiner(Answers({"working": "w", "check_is_right": False, "check": {"title": "x"}}), mold, tp.TOOLS, [], False).look_again(check, [result], For()))
    with pytest.raises(ModelError) as error:
        asyncio.run(Examiner(Answers("HTTP 503"), mold, tp.TOOLS, [], False).look_again(check, [result], For()))
    assert not isinstance(error.value, CheckDoubted)


@linux
@pytest.mark.parametrize("error", [ModelError, CheckDoubted])
def test_a_failed_check_without_a_review_never_lets_the_app_out(tmp_path, monkeypatch, error):
    """Damage is ignored, and a second check of the same rule passes. The failed one may not simply disappear."""
    checks = dict(tp.CHECKS)
    checks["R3"] = [*checks["R3"], situation("damaged and hurt", ["R3", "R5"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY], reading={"loan_id": "L-1", "injury": True})]
    monkeypatch.setattr(tp, "CHECKS", checks)

    async def down(*_, **__):
        raise error("no review")
    monkeypatch.setattr(Examiner, "look_again", down)
    builder = ScriptedBuilder(*(broken("damage is ignored") + f"# {n}\n" for n in range(9)))
    run = asyncio.run(build(tmp_path, builder, ScriptedModels(), RehearsalWorld()))
    gates = json.loads((run["folder"] / "gates.json").read_text())
    assert run["releases"] == [] and gates[0]["unreviewed_checks"] == ["R3-1"] and len(builder.tasks) == 1  # and the builder is not blamed
