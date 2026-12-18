"""Focused coverage for the durable failures found in Rehearsal N."""

import asyncio

import pytest
from test_pipeline import ASK, MOLD, PAY, STATUS, TOOLS, decided, desk, fresh, rule, situation
from test_shared_improvements import Talk, desk as discovery_desk

from harness.checks import check_checks
from harness.discovery import TOPICS, topic_problem
from harness.examiner import Examiner
from harness.gateway import Refusal
from harness.mold import preserve_transitions


def checked(check, mold=MOLD, about="R4", require_states=False):
    return check_checks({"checks": [fresh(check)]}, rule_ids={r["id"] for r in mold["rules"]}, about=about,
                        mold=mold, tools=TOOLS, samples=[], require_state_coverage=require_states)[0]


def test_discovery_keeps_a_verbatim_completion_rule_even_when_both_models_omit_it(tmp_path):
    requirement = "When the request is complete, set the message to solved."

    class Client(Talk):
        async def call(self, tool, arguments):
            return {"answer": requirement if arguments["question"] == "a" else "Refunds above 12000 US cents need approval in channel deposit-desk."}

    class Router:
        async def complete_json(self, stage, prompt, check, **options):
            if stage == "mold":
                mold = fresh(MOLD) | {"decisions": [{"decision": requirement, "source": "Q1"}]}
                for r in mold["rules"]:
                    if r["id"] in ("R2", "R3"):
                        r["source"]["ref"] = "Q2"
                return check(mold)
            assert requirement in prompt and "Explicit client instruction for a service state" in prompt
            return check({"problems": []})

    _, discovery = discovery_desk(tmp_path, Client(), Router(), team=1)
    async def run():
        await discovery.survey()
        discovery.findings.tools = TOOLS
        return await discovery.make_mold("1.0.0")

    mold = asyncio.run(run())
    recovered, = [r for r in mold["rules"] if r["text"] == requirement]
    name = recovered["id"]
    assert recovered["source"]["ref"] == "Q1" and recovered["source"]["type"] == "person"
    assert mold["order"][:-1] == MOLD["order"] and mold["order"][-1] == name
    assert requirement + " [source: person Q1]" in Examiner(None, mold, TOOLS, [])._background()

    check = situation("completion", [name], {}, [(PAY, {"amount": 500})])
    with pytest.raises(ValueError, match="requires a state change"):
        checked(check, mold, name, require_states=True)
    check["expect"]["calls"].append({"tool": STATUS, "args": {"status": "solved"}})
    assert checked(check, mold, name, require_states=True)["expect"]["calls"][-1]["tool"] == STATUS


def test_questions_and_suggestions_are_not_promoted_to_client_requirements():
    sources = {"Q1": "Could you set the message to solved?", "Q2": "A person might set the message to solved."}
    assert preserve_transitions(fresh(MOLD), TOOLS, sources, set())["rules"] == MOLD["rules"]


@pytest.mark.parametrize("timed", [False, True])
def test_examiner_rejects_an_invented_prohibition_and_keeps_an_explicit_one(timed):
    check = situation("positive result", ["R4"], {}, [(PAY, {"amount": 500})])
    if timed:
        check["expect"]["never_at"] = [{"event": 1, "tools": [STATUS]}]
    else:
        check["expect"]["never"] = [STATUS]
    with pytest.raises(ValueError, match="cited rules do not forbid desk_set_status at delivery 1"):
        checked(check)
    mold = fresh(MOLD)
    mold["rules"].append(rule("R7", "For this adjustment, do not change the message status."))
    check["rules"].append("R7")
    assert checked(check, mold)["expect"]["never_at" if timed else "never"]

    mold["rules"][-1]["text"] = "If an approval is rejected, do not change the message status."
    with pytest.raises(ValueError, match="cited rules do not forbid"):
        checked(check, mold)


@pytest.mark.parametrize("value", [0, -1, "=100-100"])
def test_examiner_cannot_request_a_nonpositive_payment(value):
    check = situation("nothing due", ["R4"], {}, [(PAY, {"amount": value})])
    with pytest.raises(ValueError, match="needs a positive amount"):
        checked(check)


@pytest.mark.parametrize("value", [0, -1])
def test_nonpositive_payment_has_no_effect_or_key_reservation(desk, value):
    store, services, _, gateway, instance = desk
    invalid = {"tool": PAY, "once": "positive-only", "arguments": {"loan_id": "L", "amount": value}}
    with pytest.raises(Refusal, match="requires a positive amount"):
        asyncio.run(gateway.perform(instance, "act", invalid, "rq"))
    assert not services.done and not store.all("SELECT * FROM business_actions")
    valid = invalid | {"arguments": {"loan_id": "L", "amount": 1}}
    asyncio.run(gateway.perform(instance, "act", valid, "rq"))
    assert [a["amount"] for t, a, _ in services.done if t == PAY] == [1]


def test_missing_citations_do_not_retry_the_plan_or_become_evidence(tmp_path):
    class Client(Talk):
        async def call(self, tool, arguments):
            return {"answer": "I do not know." if arguments["question"] == "b" else "Five days."}

    class Router:
        calls = 0

        async def complete_json(self, stage, prompt, check, **options):
            self.calls += 1
            return check({"topics": {"T1": "Q1", "T2": "Q2", "T3": "settled", "T4": "ASK"}, "look": [], "ask": []})

    router = Router()
    _, discovery = discovery_desk(tmp_path, Client(), router, team=1)

    async def run():
        await discovery.survey()
        await discovery.interview()

    asyncio.run(run())
    topics = discovery.findings.topics
    assert router.calls == 1 and set(topics) == set(TOPICS) and topics["T1"] == "Q1"
    assert all(topics[t].startswith("NOT SETTLED") for t in TOPICS if t != "T1")
    assert topic_problem("Q1", [{"seq": 1, "answer": "Ask a colleague."}], set()) is not None


@pytest.mark.parametrize("wording", [
    "While you wait for an approval leave it as it is.",
    "While you wait for an approval, leave the message status as it is and do not answer further.",
    "Until the approval decision arrives, keep the status untouched.",
    "While the approval is pending, never touch the case status.",
    "While waiting for approval, do not change it.",
    "Keep the status unchanged pending approval.",
])
@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_pending_status_prohibition_applies_on_request_but_not_on_decision(wording, decision):
    mold = fresh(MOLD)
    mold["rules"].append(rule("R7", wording))
    check = situation("approval wait", ["R2", "R7"], {"deposit": 20000}, [(ASK, {"amount": 20000})],
                      more=[decided(decision)])
    check["expect"]["never_at"] = [{"event": 1, "tools": [STATUS]}]
    assert checked(check, mold, about="R7")["expect"]["never_at"] == check["expect"]["never_at"]
    check["expect"]["never_at"][0]["event"] = 2
    with pytest.raises(ValueError, match="do not forbid desk_set_status at delivery 2"):
        checked(check, mold, about="R7")


def test_pending_status_prohibition_starts_at_the_actual_request_and_survives_another_delivery():
    mold = fresh(MOLD)
    mold["events"].append({"kind": "document.received"})
    mold["rules"].append(rule("R7", "While an approval is pending, keep the message status unchanged."))
    document = {"kind": "document.received", "now": "2027-01-12T13:00:00Z", "payload": {"message_id": "m1"}}
    later = document | {"now": "2027-01-12T14:00:00Z"}
    check = situation("evidence triggers a request", ["R2", "R7"], {"deposit": 20000}, [(ASK, {"amount": 20000})],
                      more=[document, later])
    check["expect"]["calls"][0]["event"] = 2
    check["expect"]["never_at"] = [{"event": event, "tools": [STATUS]} for event in (2, 3)]
    assert checked(check, mold, about="R7")["expect"]["never_at"] == check["expect"]["never_at"]
    check["expect"]["never_at"].append({"event": 1, "tools": [STATUS]})
    with pytest.raises(ValueError, match="do not forbid desk_set_status at delivery 1"):
        checked(check, mold, about="R7")


@pytest.mark.parametrize("wording", [
    "While waiting for approval, leave the refund amount unchanged.",
    "While waiting for approval, do not keep the status unchanged.",
])
def test_unrelated_or_negated_preservation_does_not_authorize_status_prohibition(wording):
    mold = fresh(MOLD)
    mold["rules"].append(rule("R7", wording))
    check = situation("approval wait", ["R2", "R7"], {"deposit": 20000}, [(ASK, {"amount": 20000})], never=[STATUS])
    with pytest.raises(ValueError, match="do not forbid desk_set_status"):
        checked(check, mold, about="R7")
