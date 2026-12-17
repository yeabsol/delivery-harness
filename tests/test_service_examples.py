"""The builder must know what a service answers. Found by the diagnostic run of 17 December: nobody had called `loans_find`, and the
model took its answer {"loans": [...]} for a list."""

import asyncio
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.discovery import Discovery, Findings, answers_text, declared, known_arguments, never_seen, outline
from harness.world import WorldError

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from rehearsal_world import CONTROL, SERVICES, RehearsalWorld  # noqa: E402

DATA = json.loads((Path(__file__).parent / "fixtures" / "rehearsal_l.json").read_text(encoding="utf-8").replace("deposit-approvals", "deposit-desk"))
TEXT = {"type": "string"}


def tool(*needed, read_only=None, output=None, key=False, **fields):
    properties = {n: TEXT for n in needed} | fields | ({"idempotency_key": TEXT} if key else {})
    return {"description": "", "read_only": read_only, "output_schema": output,
            "input_schema": {"type": "object", "properties": properties, "required": [*needed, *(["idempotency_key"] if key else [])]}}


class Practice:
    """The practice copy of the synthetic client, or fixed answers. It writes down what was called."""

    def __init__(self, answers=None):
        self.world, self.answers, self.calls = RehearsalWorld(), answers, []

    async def call(self, name, arguments=None, idempotency_key=None):
        self.calls.append((name, arguments))
        if self.answers is not None:
            found = self.answers[name](arguments)
            if isinstance(found, Exception):
                raise found
            return found
        return self.world.practice.call(name, arguments)


def complete(tools, samples, practice, **options):
    found, saved = Findings(tools=tools, samples=list(samples)), []
    discovery = Discovery(SimpleNamespace(stopped=lambda run: None), None, practice, {"order_id": "o-1", "run_id": "r"}, None, found, lambda f: saved.append(len(f.samples)))
    unknown = asyncio.run(discovery.complete_samples(**options))
    assert saved == [len(found.samples)]
    return unknown, found


def test_the_answer_that_the_builder_misread_is_now_fetched_from_the_practice_copy():
    practice = Practice()
    unknown, found = complete(DATA["tools"], DATA["samples"], practice)
    assert practice.calls == [("loans_find", {"email": "ana@example.test"})]
    text = answers_text(DATA["tools"], found.samples)
    line = next(x for x in text.splitlines() if x.startswith("- loans_find"))
    assert "seen in 1 real answer: {loans: [{loan_id: text, member_email: text" in line
    assert "loans_find" not in unknown and {"desk_reply", "loans_refund_deposit", "chat_request_approval"} <= set(unknown)


def test_without_the_call_the_builder_is_told_that_the_answer_is_not_known():
    assert "- loans_find -> NOT KNOWN" in answers_text(DATA["tools"], DATA["samples"])


def test_a_service_that_changes_something_is_never_tried():
    tools = {"a_get": tool("id"), "b_send": tool("id", key=True), "c_do": tool("id", read_only=False), "d_get": tool("id", read_only=True)}
    practice = Practice({n: (lambda a: {"id": "x", "n": 1}) for n in tools})
    unknown, _ = complete(tools, [{"tool": "a_get", "arguments": {"id": "x"}, "result": {"id": "x"}}], practice)
    assert [n for n, _ in practice.calls] == ["d_get"] and unknown == ["b_send", "c_do"]


def test_control_operations_are_neither_tried_nor_listed():
    tools = {t.name: {"description": "", "input_schema": t.input_schema, "output_schema": None, "read_only": None} for t in [*CONTROL, *SERVICES]}
    practice = Practice()
    unknown, found = complete(tools, DATA["samples"], practice)
    names = {t.name for t in CONTROL}
    assert not names & {n for n, _ in practice.calls} and not names & set(unknown) and not any(n in answers_text(tools, found.samples) for n in names)


def test_one_answer_can_lead_to_the_next():
    tools = {"a_list": tool(), "z_get": tool("order_id"), "b_get": tool("line_id", "order_id")}
    practice = Practice({"a_list": lambda a: {"orders": [{"order_id": "O-1"}]}, "z_get": lambda a: {"order_id": "O-1", "lines": [{"line_id": "L-7"}]},
                         "b_get": lambda a: {"line_id": "L-7"}})
    unknown, _ = complete(tools, [], practice)
    assert unknown == [] and ("b_get", {"line_id": "L-7", "order_id": "O-1"}) in practice.calls


def test_an_empty_or_refused_answer_leads_to_another_known_value():
    tools = {"a_get": tool("email"), "m_get": tool("k")}
    samples = [{"tool": "m_get", "arguments": {"k": str(i)}, "result": {"customer_email": f"{i}@x"}} for i in range(5)]
    answers = {"0@x": WorldError("not_found"), "1@x": {"rows": []}, "2@x": {"rows": [{"n": 1}]}}
    practice = Practice({"a_get": lambda a: answers[a["email"]]})
    unknown, found = complete(tools, samples, practice)
    assert len(practice.calls) == 3 and unknown == []
    assert "{rows: [{n: whole number}, ...]}" in answers_text(tools, found.samples)
    assert found.samples[5]["error"].startswith("not_found")


def test_the_number_of_calls_is_limited_and_nothing_is_invented():
    tools = {f"t{i}_get": tool("k") for i in range(9)} | {"other_get": tool("unheard_of")}
    samples = [{"tool": "t0_get", "arguments": {"k": "a"}, "result": {"k": "a"}}]
    practice = Practice({n: (lambda a: WorldError("not_found")) for n in tools})
    unknown, _ = complete(tools, samples, practice, limit=4)
    assert len(practice.calls) == 4 and "other_get" in unknown and "other_get" not in [n for n, _ in practice.calls]


@pytest.mark.parametrize("field,value,ok", [({"type": "integer"}, 5, True), ({"type": "integer"}, "5", False), ({"type": "integer"}, True, False),
                                             ({"type": "string", "enum": ["a"]}, "b", False), ({"type": "string"}, "", False), ({"type": "string"}, None, False)])
def test_only_values_of_the_right_kind_are_used(field, value, ok):
    found = known_arguments(tool("k", k=field), [{"tool": "x", "arguments": {}, "result": {"k": value}}])
    assert found == ([{"k": value}] if ok else [])


def test_values_of_different_records_are_not_mixed():
    samples = [{"tool": "x", "arguments": {}, "result": {"rows": [{"a": 1, "b": 2}, {"a": 3}, {"b": 4}]}}]
    assert known_arguments(tool("a", "b", a={"type": "integer"}, b={"type": "integer"}), samples) == [{"a": 1, "b": 2}]


def test_the_outline_joins_all_answers_and_shows_no_values():
    text = outline([{"id": "secret-1", "due": None, "lines": []}, {"id": "secret-2", "due": "2027-01-01", "lines": [{"n": 1.5}], "note": True}])
    assert text == "{id: text, due: null or text, lines: [{n: number}, ...], note?: true/false}"
    assert outline([{"lines": []}]) == "{lines: [] (entries never seen)}"
    assert outline([{"L1": {"sku": "A"}, "L2": {"sku": "B"}}]) == "{each id: {sku: text}}"


def test_a_declared_answer_is_shown_and_an_empty_declaration_is_not_one():
    schema = {"type": "object", "properties": {"rows": {"type": "array"}}}
    tools = {"a_get": tool("k", output=schema), "b_get": tool("k", output={"type": "object"})}
    assert declared(tools["a_get"]) and not declared(tools["b_get"]) and never_seen(tools, []) == ["b_get"]
    text = answers_text(tools, [])
    assert "- a_get -> declared by the service: " in text and "- b_get -> NOT KNOWN" in text


def test_every_claim_in_the_fixture_is_true_of_the_synthetic_client():
    """Each field named for loans_get exists in the practice copy; none is added."""
    _, found = complete(DATA["tools"], DATA["samples"], Practice())
    line = next(x for x in answers_text(DATA["tools"], found.samples).splitlines() if x.startswith("- loans_get"))
    real = RehearsalWorld().practice.call("loans_get", {"loan_id": "L-900"})
    assert set(re.findall(r"(\w+)\??: ", line.partition("{")[2])) == set(real) and "returned_on: text or null" in line


def test_a_rehearsal_reports_each_stage_and_spares_the_shared_quota(tmp_path, monkeypatch):
    import rehearse
    from harness.routing import LIMITS
    from harness.store import Store
    store = Store(tmp_path / "state" / "harness.sqlite3")
    entry = store.start_stage(product_id="p", order_id="o", run_id="r", stage="mold", harness="direct", model="none", issue=None)

    def call(entry_id, model, outcome, tokens):
        store.add_model_call(at=1.0, run_id="r", product_id="p", entry_id=entry_id, request_id=None, stage="mold", model=model, input_tokens=tokens,
                             output_tokens=tokens, cost_usd=0.0, latency_ms=5, outcome=outcome, note="")
    call(entry, "gemini:a", "failed", None), call(entry, "openrouter:b", "ok", 70), call(None, "gemini:a", "ok", 3)
    assert rehearse.stages(store, done_only=True) == []
    store.finish_stage(entry, outcome="ok", duration_ms=1500, input_tokens=70, output_tokens=70, cost_usd=0, commit_sha=None, note="", model="openrouter:b")
    row, = rehearse.stages(store, done_only=True)
    assert (row["result"], row["seconds"], [(m["model"], m["calls"], m["failed_calls"]) for m in row["models"]]) == (
        "ok", 1.5, [("gemini:a", 1, 1), ("openrouter:b", 1, 0)])
    total = {m["model"]: (m["calls"], m["outside_stages"]) for m in rehearse.consumption(store)}
    assert total == {"gemini:a": (2, 1), "openrouter:b": (1, 0)}
    assert "| mold | ok | 1.5 |" in rehearse.table({"stages": [row], "models": rehearse.consumption(store)})
    monkeypatch.setattr(rehearse, "LIMITS", changed := dict(LIMITS))
    rehearse.spare_flash(4)
    assert {changed[n].rpd for n in changed if n.startswith("gemini:") and "lite" not in n} == {4}
    assert changed["gemini:gemini-3.5-flash-lite"] == LIMITS["gemini:gemini-3.5-flash-lite"]
