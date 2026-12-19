"""Track A end to end: the examiner states the outcome, the harness supplies the records, the gate counts what is covered.

No network and no real model. The scripted examiner answers in the form of the new task, built from the old checks of
test_pipeline.py by scripts/legacy_templates.py.
"""

import asyncio
import json
import sys
from copy import deepcopy
from pathlib import Path

import httpx2
import pytest
import test_bundles as shop
import test_pipeline as base
from test_bundles import MOLD as SHOP_MOLD
from test_bundles import SAMPLES as SHOP_SAMPLES
from test_bundles import TOOLS as SHOP_TOOLS

from harness.bundles import Bundle, BundleSet, Unit
from harness.examiner import TRIES, Examiner
from harness.pipeline import verdict
from harness.routing import For

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from legacy_templates import to_template  # noqa: E402

MARKER = "The HARNESS supplies every record"


def bundles_in(prompt: str) -> BundleSet:
    """The bundles that the examiner was shown, read back from its prompt."""
    found = []
    for line in prompt.splitlines():
        if line.startswith('{"bundle"'):
            shown = json.loads(line)
            units = [Unit(n, r["service"], r["arguments"], r["answer"], role=r["role"], slot=r["record"]) for n, r in enumerate(shown["records"])]
            found.append(Bundle(shown["bundle"], units, shown["event_kinds"], shown["event_payload"], []))
    return BundleSet(found)


GUARDED = deepcopy(base.MOLD)
GUARDED["guards"][0]["rules"] = ["R2"]


class Templates(base.ScriptedModels):
    """Writes templates for the checks of test_pipeline.py. `only` limits which checks a rule gets."""

    seen_templates: list[list[dict]]

    def __init__(self, only=None):
        super().__init__()
        self.only, self.seen_templates = only or {}, []

    def answer(self, prompt):
        if MARKER not in prompt:
            return super().answer(prompt) if "You write the mold" not in prompt else GUARDED
        name = base.re.search(r"for rule (R\d)", prompt).group(1)
        checks = self.only.get(name, base.CHECKS[name])
        bundles = bundles_in(prompt)
        templates = [to_template(deepcopy(c), bundles, GUARDED, base.TOOLS) for c in checks]
        self.seen_templates.append(templates)
        return {"checks": templates}


def run(tmp_path, models, builder, **options):
    return asyncio.run(base.build(tmp_path, builder, models, base.RehearsalWorld(), bundled=True, **options))


# --- the whole way -----------------------------------------------------------------------------------------------------------


@base.linux
def test_an_order_goes_live_with_tests_whose_records_all_come_from_bundles(tmp_path):
    models, builder = Templates(), base.ScriptedBuilder(base.GOOD)
    result = run(tmp_path, models, builder, shift=True)
    assert result["status"]["state"] == "live"
    gate = json.loads((result["folder"] / "gates.json").read_text())[-1]
    assert gate["released"] and gate["test_data_mode"] == "bundles" and not gate["rules_uncovered"] and not gate["rules_without_check"]
    assert set(gate["test_data"]) == {r["id"] for r in base.MOLD["rules"]}
    assert all(d["valid"] >= 1 and not d["uncovered"] and d["regenerated"] == 0 for d in gate["test_data"].values())
    assert gate["test_data"]["R2"] == {"tests": 3, "valid": 3, "regenerated": 0, "uncovered": []}
    checks = json.loads((result["folder"] / "checks.json").read_text())
    every = [c for group in checks.values() for c in group]
    assert all(c["bundle"] == "B1" and "template" in c for c in every)
    # Every id of every test is the id of a record of the bundle; a variant is recorded and never touches an id.
    for c in every:
        by_tool = {w["tool"]: w["result"] for w in c["world"]}
        assert by_tool["loans_get"]["loan_id"] == "L-900" and by_tool["desk_get_message"]["message_id"] == "P-1"
        assert by_tool["loans_get"]["member_email"] == by_tool["desk_get_message"]["message"]["from"] == "ana@example.test"
        assert c["deliveries"][0]["payload"] == {"message_id": "P-1"}
        assert not any(v["field"].endswith("_id") or v["field"].endswith("email") for v in c["variants"])
    late = next(c for c in checks["R4"])
    assert {v["field"] for v in late["variants"]} >= {"returned_on"} and late["expect"]["calls"][0]["args"] == {"amount": 3500}
    testgen = json.loads((result["folder"] / "testgen.json").read_text())
    assert testgen["mode"] == "bundles" and testgen["bundles"] == ["B1"] and testgen["rules"]["R4"]["valid"] == 1
    assert result["report"]["result"] == "PASS"


@base.linux
@pytest.mark.parametrize("repair", [False, True])
def test_a_rule_without_its_approval_behaviours_stops_the_release_until_they_are_shown(tmp_path, repair):
    """R2 is the rule of an approval guard. Its request and both decisions are essential: the at-limit test alone is not enough."""
    class Partial(Templates):
        asked = 0

        def answer(self, prompt):
            if MARKER in prompt and "for rule R2:" in prompt:
                Partial.asked += 1
                self.only = {"R2": base.CHECKS["R2"][1:] if repair and Partial.asked > TRIES else base.CHECKS["R2"][:1]}
            return super().answer(prompt)

    models = Partial()
    result = run(tmp_path, models, base.ScriptedBuilder(base.GOOD))
    gates = json.loads((result["folder"] / "gates.json").read_text())
    wanted = ["request chat_request_approval", "chat_request_approval decision approved", "chat_request_approval decision rejected"]
    # While it lacks them, the gate says so, whatever the other tests do.
    assert gates[0]["rules_uncovered"] == {"R2": wanted} and not gates[0]["released"]
    assert gates[0]["test_data"]["R2"]["uncovered"] == sorted(wanted) and gates[0]["test_data"]["R2"]["valid"] == 1
    assert any("still has no valid check for" in p and "decision approved" in p for _, p in models.seen)  # the examiner was told, exactly
    if repair:
        assert result["status"]["state"] == "live" and gates[-1]["released"] and gates[-1]["rules_uncovered"] == {}
        assert gates[-1]["test_data"]["R2"]["valid"] == 3
    else:
        assert result["status"]["state"] == "failed" and not result["releases"]
        assert all(not g["released"] and g["rules_uncovered"] == {"R2": wanted} for g in gates)


# --- the examiner alone ------------------------------------------------------------------------------------------------------------


class Answers(httpx2.AsyncBaseTransport):
    """Answers with the given JSON in turn; the last one repeats. Keeps every prompt."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    async def handle_async_request(self, request):
        body = json.loads(await request.aread())
        self.prompts.append("\n".join(str(m["content"]) for m in body["messages"]))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return httpx2.Response(200, json={"model": body["model"], "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                                          "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]})


def examiner(tmp_path, transport):
    return Examiner(base.router_on(base.store_in(tmp_path), transport), SHOP_MOLD, SHOP_TOOLS, SHOP_SAMPLES)


def write(rule, who, tmp_path, *answers):
    transport = Answers(*answers)
    who = who(tmp_path, transport)
    found = asyncio.run(who.write(next(r for r in SHOP_MOLD["rules"] if r["id"] == rule), For()))
    return who, transport, found


def test_an_invalid_test_goes_back_with_the_exact_reason_and_is_regenerated(tmp_path):
    wrong = shop.tpl(message="Please refund {order_ref}")
    who, transport, found = write("M1", examiner, tmp_path, {"checks": [wrong]}, {"checks": [shop.tpl()]})
    assert len(transport.prompts) == 2 and not who.refused and len(found) == 1
    assert "{order_ref}: no record of the sender in bundle B1 has a field 'order_ref'" in transport.prompts[1]
    assert who.report["M1"] == {"mode": "bundles", "tests": 2, "valid": 1, "regenerated": 1, "uncovered": []}
    assert found[0]["template"] == shop.tpl() and found[0]["variants"] == []


def test_a_test_that_stays_invalid_is_kept_as_a_refusal_with_its_reason_never_dropped(tmp_path):
    wrong = shop.tpl(title="wrong", message="Please refund {order_ref}")
    who, transport, found = write("M1", examiner, tmp_path, {"checks": [shop.tpl(), wrong]})
    assert len(transport.prompts) == TRIES  # bounded
    assert [c["title"] for c in found] == ["missing part"]
    refused = [r for r in who.refused if "template" in r]
    assert [r["template"]["title"] for r in refused] == ["wrong"] and "order_ref" in refused[0]["problems"][0]
    assert who.report["M1"]["tests"] == 2 * TRIES and who.report["M1"]["valid"] == 1 and who.report["M1"]["regenerated"] == TRIES - 1


def test_the_gate_refuses_a_rule_whose_essential_behaviours_have_no_valid_test(tmp_path):
    who, _, found = write("M2", examiner, tmp_path, {"checks": [shop.tpl(rules=["M2"])]})
    assert who.report["M2"]["uncovered"] == [f"request {shop.ASK}", f"{shop.ASK} decision approved", f"{shop.ASK} decision rejected"]
    checks = {"M2": [c | {"id": "M2-1"} for c in found], "M1": [], "M3": []}
    gate = verdict(SHOP_MOLD, checks, [base.Result("M2-1", ["M2"], "plain", True)], None, SHOP_TOOLS)
    assert gate["released"] is False and gate["rules_uncovered"]["M2"] == who.report["M2"]["uncovered"]
    assert gate["rules_without_check"] == ["M1", "M3"]
    assert gate["test_data"]["M2"] == {"tests": 0, "valid": 1, "regenerated": 0, "uncovered": who.report["M2"]["uncovered"]}


def test_without_bundles_the_examiner_works_as_before_and_says_so(tmp_path):
    transport = Answers({"checks": []})
    who = Examiner(base.router_on(base.store_in(tmp_path), transport), base.MOLD, base.TOOLS, [])
    assert not who.bundles.bundles and "BASE RECORDS" in who._background() and "BUNDLES" not in who._background()


def test_the_examiner_sees_the_bundles_and_is_told_to_write_no_record_values(tmp_path):
    prompt = examiner(tmp_path, Answers({}))._background()
    assert prompt.count("BUNDLES (records that the harness supplies") == 1 and '"bundle": "B2"' in prompt and "BASE RECORDS" not in prompt
    from harness.examiner import TASK_BUNDLE
    assert "You write no record values" in TASK_BUNDLE and "every id stays" not in TASK_BUNDLE and "Ids and e-mail addresses can never be changed" in TASK_BUNDLE


def test_a_corrected_template_is_checked_again_before_it_replaces_the_old_one(tmp_path):
    who, _, found = write("M1", examiner, tmp_path, {"checks": [shop.tpl()]})
    better = shop.tpl(title="better", vary=[{"record": "shop_get_order", "field": "gift", "op": "set_flag", "value": True}])
    again = Answers({"working": "w", "check_is_right": False, "check": better})
    who.router = base.router_on(base.store_in(tmp_path / "again"), again)
    right, _, new = asyncio.run(who.look_again(found[0] | {"id": "M1-1"}, [base.Result("M1-1", ["M1"], "plain", False)], For()))
    assert right is False and new["variants"][0]["to"] is True and new["template"] == better
    assert "template" in again.prompts[0] and "cannot be wrong" in again.prompts[0]
