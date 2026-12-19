"""The build pipeline against the synthetic client, with scripted models. Nothing here uses a network or a real model."""

import asyncio
import json
import re
import subprocess
import sys
from pathlib import Path

import httpx2
import pytest
from support import make_secret, running

from harness import jail
from harness.examiner import TRIES
from harness.builder import problems_in
from harness.checks import Bench, Result, calculate, check_checks
from harness.config import Settings
from harness.consent import note_event
from harness.discovery import MAX_QUESTIONS, TOPICS
from harness.evidence import export, reconcile
from harness.examiner import Examiner
from harness.forge import DirectoryForge
from harness.gateway import Gateway, Instance, NotNow, Refusal
from harness.mold import Guard, check_mold, render
from harness.pipeline import SKELETON, _report, verdict
from harness.routing import LIMITS, For, NoModel, Router, RunStopped, read_json
from harness.store import Store, digest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import rehearsal_world  # noqa: E402
from rehearsal_world import SERVICES, RehearsalWorld  # noqa: E402

rehearsal_world.CHANNEL = "deposit-desk"  # the channel of these fixtures

GOOD = (Path(__file__).parent / "juniper_logic.py").read_text(encoding="utf-8")
TOOLS = {t.name: {"description": t.description, "input_schema": t.input_schema, "output_schema": None, "read_only": None}
         for t in SERVICES}
KEYS = dict(gemini_api_key="synthetic-gemini", groq_api_key="synthetic-groq", builder_model="gemini:gemini-3.6-flash",
            examiner_model="groq:openai/gpt-oss-120b")
linux = pytest.mark.skipif(sys.platform != "linux", reason="the jail needs Linux")


def rule(name, text, kind="decision", source=None):
    return {"id": name, "kind": kind, "text": text, "source": source or {"type": "person", "ref": "Q1", "reason": "they said so"}}


MOLD = {
    "purpose": "Pays deposits back.", "success": [], "precedence": ["R5 first"], "order": ["R5", "R3", "R6", "R1", "R4", "R2"],
    "order_defaults": [{"first": "R5", "then": "R6", "reason": "a person decides"}], "open_points": ["R6"], "decisions": [],
    "events": [{"kind": "message.created", "means": "a message", "payload": {"message_id": "id"}, "product_must": "answer"}],
    "rules": [rule("R1", "On time and undamaged: the whole deposit.", "money"),
              rule("R2", "Above 12000 cents needs approval.", "money"), rule("R3", "A damaged tool goes to staff. Requests to the treasurer go to the channel deposit-desk."),
              rule("R4", "500 cents less for each late day.", "money"), rule("R5", "An injury goes to staff.", "safety"),
              rule("R6", "Without a loan number, ask for it.", source={"type": "default", "ref": "", "reason": "careful"})],
    "readings": [{"name": "loan_id", "type": "text", "question": "Which loan number?"},
                 {"name": "injury", "type": "yes_no", "question": "Was somebody hurt?"}],
    "services": [{"tool": "loans_get", "use": "the loan"}],
    "guards": [{"tool": "loans_refund_deposit", "amount_field": "amount", "limit": 12000,
                "approval_tool": "chat_request_approval", "approval_amount_field": "amount", "approval_route": {"channel": "deposit-desk"}}]}
PAY, ASK, STATUS = "loans_refund_deposit", "chat_request_approval", "desk_set_status"


def situation(name, rules, loan, calls, never=(), reading=None, more=()):
    record = {"loan_id": "L-1", "member_email": "a@example.test", "tool": "saw", "deposit": 5000, "due_on": "2027-01-10",
              "returned_on": "2027-01-10", "damaged": False, "refunded": 0} | loan
    return {"title": name, "rules": rules, "reading": {"loan_id": "L-1", "injury": False} if reading is None else reading,
            "world": [{"tool": "desk_get_message", "args": {"message_id": "m1"}, "result": {
                "message_id": "m1", "message": {"from": "a@example.test", "text": ""}, "text": "hello", "status": "new", "replies": []}},
                      {"tool": "loans_get", "args": {"loan_id": "L-1"}, "result": record}],
            "deliveries": [{"kind": "message.created", "now": "2027-01-12T12:00:00+00:00", "payload": {"message_id": "m1"}}, *more],
            "expect": {"calls": [{"tool": t, "args": a} for t, a in calls], "never": list(never)}}


def decided(answer):
    return {"kind": "approval.decided", "now": "2027-01-12T13:00:00+00:00",
            "payload": {"approval_id": "$approval_1", "decision": answer, "amount": 20000, "by": "x", "event_id": "ev"}}


CHECKS = {
    "R1": [situation("on time", ["R1"], {}, [(PAY, {"amount": "=5000"}), (STATUS, {"status": "solved"})])],
    "R2": [situation("at the limit", ["R2"], {"deposit": 12000}, [(PAY, {"amount": 12000})], [ASK]),
           situation("approved", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000}), (PAY, {"amount": 20000})],
                     more=[decided("approved")]),
           situation("rejected", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000}), (STATUS, {"status": "with_staff"})], [PAY],
                     more=[decided("rejected")])],
    "R3": [situation("damaged", ["R3"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY])],
    "R4": [situation("three days late", ["R4"], {"returned_on": "2027-01-13"}, [(PAY, {"amount": "=5000-3*500"})])],
    "R5": [situation("hurt", ["R5"], {}, [(STATUS, {"status": "with_staff"})], [PAY], reading={"loan_id": "L-1", "injury": True})],
    "R6": [situation("no number", ["R6"], {}, [(STATUS, {"status": "waiting_on_member"})], [PAY], reading={"injury": False})],
}


def fresh(value):
    return json.loads(json.dumps(value))


# The client's change: 300 instead of 500 cents per late day, at most 2000, and approval above 15000. Older cases keep the old rule.
CHANGED_RULES = [rule("R2", "Above 15000 cents needs approval.", "money", {"type": "request", "ref": "request", "reason": "the change"}),
                 rule("R4", "300 cents less for each late day, at most 2000.", "money", {"type": "request", "ref": "request", "reason": "the change"})]
CHANGED_CHECKS = {
    "R2": [situation("at the new limit", ["R2"], {"deposit": 15000}, [(PAY, {"amount": 15000})], [ASK]), *CHECKS["R2"][1:]],
    "R4": [situation("three days late", ["R4"], {"returned_on": "2027-01-13"}, [(PAY, {"amount": "=5000-3*300"})]),
           situation("ten days late", ["R4"], {"returned_on": "2027-01-20"}, [(PAY, {"amount": "=5000-2000"})])]}
CHANGED = GOOD.replace("- 500 * late", "- min(2000, 300 * late)").replace("amount > 12000", "amount > 15000")


class ScriptedModels(httpx2.AsyncBaseTransport):
    """Answers like the providers do, by the task in the prompt. Every request is kept."""

    def __init__(self):
        self.seen = []

    async def handle_async_request(self, request):
        body = json.loads(await request.aread())
        prompt = "\n".join(str(m["content"]) for m in body["messages"])
        self.seen.append((body["model"], prompt))
        return httpx2.Response(200, json={
            "model": body["model"], "usage": {"prompt_tokens": 100, "completion_tokens": 10},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(self.answer(prompt))}}]})

    @staticmethod
    def answer(prompt):
        if "Return only one JSON object with all the names above" in prompt:  # the reader
            text = prompt.split("<<<")[1]
            found = re.search(r"L-\d+", text)
            return {"loan_id": found and found.group(), "injury": "hurt my hand" in text}
        if "YOUR CHECK" in prompt:
            return {"working": "done again", "check_is_right": True, "check": None}
        if "You test a software product" in prompt:
            name = re.search(r"for rule (R\d)", prompt).group(1)
            return {"checks": (CHANGED_CHECKS if "300 cents" in prompt else CHECKS)[name]}
        if "A product is live and its client wants a change" in prompt:
            if "No more questions are possible" not in prompt:
                return {"ask": [{"person": "olek", "question": "Does the new rule count for the old messages?", "why": "the date"}]}
            return {"summary": "300 cents per late day, at most 2000; approval above 15000", "rules": CHANGED_RULES, "removed": [],
                    "guards": [MOLD["guards"][0] | {"limit": 15000}]}
        if "Compare the specification" in prompt:
            return {"problems": []}
        if "You write the mold" in prompt:
            return MOLD
        if "Split the work" in prompt:
            return {"issues": [{"title": "Deposits", "rules": [r["id"] for r in MOLD["rules"]], "done_when": "deposits are paid"}]}
        if "Round 1 of" in prompt:
            return {"topics": dict.fromkeys(TOPICS, "ASK"), "look": [
                        {"tool": "loans_get", "arguments": {"loan_id": "L-900"}},
                        {"tool": "desk_get_message", "arguments": {"message_id": "P-1"}},
                        {"tool": PAY, "arguments": {"loan_id": "L-900", "amount": 100}}],
                    "ask": [{"person": "olek", "question": "Above which amount do you need to approve?", "why": "the limit"}]}
        return {"topics": dict.fromkeys(TOPICS, "Q1"), "ask": [], "look": []}


class ScriptedBuilder:
    """Hands in prepared code instead of running a coding harness. Keeps what it was told and what it could see."""

    name = "aider"

    def __init__(self, *versions):
        self.versions, self.tasks, self.saw = list(versions), [], []

    async def run(self, stage, product, work, task, call):
        self.tasks.append((stage, task))
        files = (p.relative_to(product).as_posix() for p in product.rglob("*") if p.is_file())
        self.saw.append(sorted(f for f in files if not f.startswith(".git/")))
        return self.versions.pop(0)


def store_in(tmp_path):
    return Store(tmp_path / "s" / "a.sqlite3")


def finds(store, request, product="p", **answer):
    """What the client's service answered about the message or record of this event. Only this connects a payment with it."""
    given = dict(list(answer.items())[:1])
    store.put_state(product, f"_look/{request}/{digest([given, answer])}", {"value": answer, "tool": "desk_get_message", "arguments": given}, "1")


def router_on(store, transport=None, **options):
    return Router(Settings(**KEYS), store, transport=transport, **options)


# --- isolation -----------------------------------------------------------------------------------------------------
PROBE = """
import json, os, socket, sys
def attempt(work):
    try:
        work(); return "open"
    except (PermissionError, ConnectionRefusedError) as error:
        return type(error).__name__
private, allowed, closed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
print(json.dumps({
 "read a private check": attempt(lambda: open(private).read()),
 "list its folder": attempt(lambda: os.listdir(os.path.dirname(private))),
 "write over it": attempt(lambda: open(private, "w")),
 "link to it": attempt(lambda: (os.symlink(private, "link"), open("link").read())),
 "the harness's environment": attempt(lambda: open(f"/proc/{os.getppid()}/environ").read()),
 "the harness's code": attempt(lambda: open("/app/src/harness/pipeline.py").read()),
 "stop the harness": attempt(lambda: os.kill(os.getppid(), 0)),
 "another port": attempt(lambda: socket.create_connection(("127.0.0.1", closed), 2)),
 "its own port": attempt(lambda: socket.create_connection(("127.0.0.1", allowed), 2)),
 "its own folder": attempt(lambda: open("mine", "w").write("x"))}))
"""


@linux
def test_a_confined_process_reaches_only_what_it_was_given(tmp_path):
    work, private = tmp_path / "work", tmp_path / "private" / "checks.json"
    work.mkdir(), private.parent.mkdir()
    private.write_text("hidden")
    command = jail.command([sys.executable, "-c", PROBE, private, 9, 8], write=[work], connect=[9])
    found = json.loads(subprocess.run(command, cwd=work, capture_output=True, text=True, check=True).stdout)
    assert found.pop("its own folder") == "open"
    assert found.pop("its own port") == "ConnectionRefusedError"  # allowed; nobody listens there
    assert set(found.values()) == {"PermissionError"}, found
    assert private.read_text() == "hidden"


@linux
def test_without_a_jail_nothing_starts(tmp_path):
    code = ("import sys; sys.path.insert(0, 'src/harness'); import jail\n"
            "jail._call = lambda number, *a: 3\n"
            f"jail.main(['--', '/usr/bin/touch', {str(tmp_path / 'started')!r}])")
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent, capture_output=True, text=True)
    assert done.returncode and "too old" in done.stderr and not (tmp_path / "started").exists()


@pytest.mark.parametrize("code,problem", [
    ("import os\ndef handle(event, ctx): pass", "import of os"),
    ("from .server import x\ndef handle(event, ctx): pass", "import from .server"),
    ("def handle(event, ctx): open('x')", "open is not allowed"), ("def handle(event, ctx): ().__class__", "__class__"),
    ("def handle(event): pass", "must define handle"), ("def handle(event, ctx) pass", "line 1")])
def test_code_is_looked_at_before_it_runs(code, problem):
    assert any(problem in p for p in problems_in(code)) and problems_in(GOOD) == []


# --- models --------------------------------------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds


class Provider(httpx2.AsyncBaseTransport):
    def __init__(self, statuses=None):
        self.statuses, self.asked = statuses or {}, []

    async def handle_async_request(self, request):
        model = json.loads(await request.aread())["model"]
        self.asked.append(model)
        return httpx2.Response(self.statuses.get(model, 200), json={
            "model": model, "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})


def test_a_busy_model_is_passed_over_and_every_call_is_recorded(tmp_path):
    store, clock = store_in(tmp_path), Clock()
    # Explicit test route exercises 503, 429 and success regardless of stage model allocation.
    provider = Provider({"gemini-3.6-flash": 503, "gemini-3.8-flash": 429})
    router = router_on(store, provider, clock=clock, sleep=clock.sleep, routes={"implement": (
        "gemini:gemini-3.6-flash", "gemini:gemini-3.8-flash", "gemini:gemini-3.5-flash-lite")})
    answer = asyncio.run(router.complete("implement", "write", call=For("run", "product", "entry")))
    assert answer.requested_model == "gemini-3.5-flash-lite"
    rows = store.all("SELECT model, outcome, input_tokens FROM model_calls ORDER BY call_id")
    assert [(r["outcome"], r["input_tokens"]) for r in rows] == [("failed", None), ("failed", None), ("ok", 7)]
    used = store.stage_usage("entry")
    assert (used["input_tokens"], used["output_tokens"], used["calls"]) == (7, 3, 3)
    assert used["models"] == "gemini:gemini-3.5-flash-lite"


def test_the_daily_limit_is_never_passed(tmp_path):
    store, provider, clock = store_in(tmp_path), Provider(), Clock()
    router = router_on(store, provider, clock=clock, sleep=clock.sleep, routes={"mold": ("gemini:gemini-3.6-flash",)})

    async def many():
        for _ in range(25):
            await router.complete("mold", "x", patience_s=600)
    with pytest.raises(NoModel):
        asyncio.run(many())
    assert len(provider.asked) == LIMITS["gemini:gemini-3.6-flash"].rpd == 20
    times = [r["at"] for r in store.all("SELECT at FROM model_calls ORDER BY at")]
    assert all(b - a > 60 for a, b in zip(times, times[5:]))  # at most five in any minute


def test_a_cut_off_answer_and_a_slow_model_go_to_the_backup(tmp_path):
    """Seen on 16 December: one model thought until its answer was cut off, another did not answer in time."""
    class Awkward(Provider):
        async def handle_async_request(self, request):
            body = json.loads(await request.aread())
            self.asked.append((body["model"], body.get("reasoning_effort")))
            if len(self.asked) == 1:
                raise httpx2.ReadTimeout("slow")
            cut = len(self.asked) == 2
            return httpx2.Response(200, json={"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 90},
                                              "choices": [{"finish_reason": "length" if cut else "stop", "message": {"content": "x"}}]})
    store, provider, clock = store_in(tmp_path), Awkward(), Clock()
    names = ("gemini:gemini-3.6-flash", "gemini:gemini-3.8-flash", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free")
    router = Router(Settings(**KEYS, openrouter_api_key="synthetic"), store, transport=provider, clock=clock, sleep=clock.sleep,
                    routes={"fix": names})
    answer = asyncio.run(router.complete("fix", "x", whole=True))
    assert answer.output_tokens == 80  # with the thinking that only the total shows
    assert provider.asked == [("gemini-3.6-flash", "low"), ("gemini-3.8-flash", "low"), ("nvidia/nemotron-3-ultra-550b-a55b:free", None)]
    asyncio.run(router.complete("fix", "y"))
    assert provider.asked[-1][0] != "gemini-3.6-flash"  # not tried again at once


def test_a_request_that_is_too_large_for_a_model_is_not_sent_to_it(tmp_path):
    router = router_on(store_in(tmp_path))
    assert router.wait_for("groq:openai/gpt-oss-120b", 8001) is None
    assert router.wait_for("groq:openai/gpt-oss-120b", 7999) == 0


def test_the_examiner_is_never_a_model_that_may_build(tmp_path):
    same = KEYS | {"builder_model": "groq:openai/gpt-oss-120b"}
    router = Router(Settings(**same), store_in(tmp_path))
    assert "groq:openai/gpt-oss-120b" in router.candidates("implement")
    for stage in ("examine", "review_check"):
        assert not {m.rpartition("/")[2] for m in router.candidates(stage)} & {"gpt-oss-120b", "gemini-3.6-flash"}


def test_the_kill_switch_and_the_budget_stop_the_models(tmp_path):
    store, provider = store_in(tmp_path), Provider()
    router = router_on(store, provider, max_calls_per_run=2)

    async def go():
        store.stop_run("stopped", "the owner said so")
        with pytest.raises(RunStopped, match="the owner said so"):
            await router.complete("plan", "x", call=For("stopped"))
        for _ in range(2):
            await router.complete("plan", "x", call=For("busy"))
        with pytest.raises(RunStopped, match="budget"):
            await router.complete("plan", "x", call=For("busy"))
    asyncio.run(go())
    assert len(provider.asked) == 2 and store.stopped("busy")


def test_a_recorded_answer_costs_no_quota(tmp_path):
    store, provider = store_in(tmp_path), Provider()
    router = router_on(store, provider, recordings=tmp_path / "kept")
    first, second = (asyncio.run(router.complete("plan", "same")) for _ in range(2))
    assert first == second and len(provider.asked) == 1
    assert [r["outcome"] for r in store.all("SELECT outcome FROM model_calls ORDER BY call_id")] == ["ok", "recorded"]


def test_unusable_json_goes_back_to_the_model_with_the_reason(tmp_path):
    class Learning(Provider):
        async def handle_async_request(self, request):
            turns = json.loads(await request.aread())["messages"]
            self.asked.append(turns)
            content = "```json\n{\"n\": 2}\n```" if len(turns) > 1 else "{\"n\": \"two\"}"
            return httpx2.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})

    def check(value):
        if not isinstance(value["n"], int):
            raise ValueError("n must be a number")
        return value["n"]
    provider = Learning()
    assert asyncio.run(router_on(store_in(tmp_path), provider).complete_json("plan", "x", check)) == 2
    assert "n must be a number" in provider.asked[1][-1]["content"]
    with pytest.raises(ValueError):
        read_json("no json here")


# --- the gateway ------------------------------------------------------------------------------------------------------------
class Services:
    """Counts what really reaches the client."""

    def __init__(self):
        self.done, self.fail = [], 0

    async def schemas(self):
        return TOOLS

    async def look(self, tool, arguments):
        return {"tool": tool}

    async def act(self, tool, arguments, key):
        if self.fail:
            self.fail -= 1
            raise NotNow("503")
        self.done.append((tool, arguments, key))
        return {"approval_id": "ap-1"} if tool == ASK else {
            "ok": len(self.done)} | ({"refund_id": f"rf-{len(self.done)}", "status": "settled"} if tool == PAY else {})


@pytest.fixture
def desk(tmp_path):
    store, services = store_in(tmp_path), Services()
    instance = Instance("p", "1.0.0", services, [Guard(PAY, "amount", 12000, ASK, "amount", approval_route={"channel": "c"})], store, "run")
    gateway = Gateway(router_on(store))
    note_event(store, "p", "rq", "loan.returned", {"loan_id": "L"}, "1.0.0")

    def act(tool, once, approval_id=None, approves=None, **arguments):
        return asyncio.run(gateway.perform(
            instance, "act", {"tool": tool, "once": once, "approval_id": approval_id, "approves": approves, "arguments": arguments}, "rq"))
    return store, services, act, gateway, instance


def test_one_name_acts_once_even_with_other_arguments(desk):
    store, services, act, *_ = desk
    assert act(PAY, "m1/refund", loan_id="L", amount=100) == act(PAY, "m1/refund", loan_id="L", amount=100)
    assert act(PAY, "m1/refund", loan_id="L", amount=900) == {"ok": 1, "refund_id": "rf-1", "status": "settled"}
    assert len(services.done) == 1
    assert [r["outcome"] for r in store.all("SELECT outcome FROM service_calls ORDER BY call_id")] == ["ok", "repeated", "conflict"]


def test_a_failed_action_is_repeated_under_the_same_key(desk):
    _, services, act, *_ = desk
    services.fail = 1
    with pytest.raises(NotNow):
        act(PAY, "m1/refund", loan_id="L", amount=100)
    act(PAY, "m1/refund", loan_id="L", amount=100)
    assert [key for *_, key in services.done] == [f"p/{PAY}/m1/refund"]


def test_an_amount_above_the_limit_needs_its_own_approval(desk):
    store, services, act, *_ = desk

    def refused(code, **call):
        with pytest.raises(Refusal) as error:
            act(PAY, **call)
        assert error.value.code == code
    act(PAY, "limit", loan_id="L", amount=12000)
    refused("approval_required", once="m1", loan_id="L", amount=12001)
    act(ASK, "m1", channel="c", subject="s", amount=15000, approves={"tool": PAY, "once": "m1", "arguments": {"loan_id": "L", "amount": 15000}})
    refused("approval_required", once="m1", approval_id="ap-1", loan_id="L", amount=15000)  # not decided yet
    store.decide_approval("p", "ap-1", "approved", {})
    store.decide_approval("p", "ap-1", "rejected", {})  # the first decision stands
    refused("approval_required", once="m1", approval_id="ap-1", loan_id="L", amount=15001)  # more than approved
    act(PAY, "m1", approval_id="ap-1", loan_id="L", amount=15000)
    refused("approval_required", once="m2", approval_id="ap-1", loan_id="L", amount=15000)
    assert [a["amount"] for t, a, _ in services.done if t == PAY] == [12000, 15000]


@pytest.mark.parametrize("body,code", [
    ({"tool": PAY, "once": "", "arguments": {"loan_id": "L", "amount": 1}}, "needs_once"),
    ({"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": "1"}}, "invalid_arguments"),
    ({"tool": "loans_get", "once": "x", "arguments": {"loan_id": "L"}}, "wrong_call"),
    ({"tool": "mark_build_complete", "once": "x", "arguments": {}}, "unknown_tool")])
def test_wrong_calls_never_reach_the_client(desk, body, code):
    _, services, _, gateway, instance = desk
    with pytest.raises(Refusal) as error:
        asyncio.run(gateway.perform(instance, "act", body, "rq"))
    assert error.value.code == code and services.done == []


def test_nothing_changes_after_the_kill_switch(desk):
    store, services, act, *_ = desk
    store.stop_run("run", "stop")
    with pytest.raises(NotNow):
        act(PAY, "m1", loan_id="L", amount=1)
    assert services.done == []
    store.resume_run("run")
    act(PAY, "m1", loan_id="L", amount=1)
    assert len(services.done) == 1


# --- mold and checks ----------------------------------------------------------------------------------------------------------
def test_a_mold_without_sources_or_with_unknown_tools_is_refused():
    assert check_mold(fresh(MOLD), TOOLS, 1, set()) == MOLD
    wrong = fresh(MOLD)
    wrong["rules"][0]["source"] = {"type": "person", "ref": "Q9", "reason": "r"}
    wrong["rules"][1]["source"] = {"type": "person", "ref": "she said", "reason": "r"}
    wrong["guards"][0]["amount_field"] = "cents"
    with pytest.raises(ValueError) as error:
        check_mold(wrong, TOOLS, 1, set())
    assert all(part in str(error.value) for part in ("no answer Q9", "R2: a rule from a person", "no argument 'cents'"))


def test_defaults_are_marked_for_people_too():
    text = render(MOLD | {"version": "1.0.0", "client": "c", "order_id": "o", "run_id": "r"})
    marked = [line for line in text.splitlines() if "DEFAULT" in line]
    assert len(marked) == 1 and marked[0].startswith("| R6 |")


def test_the_examiner_states_sums_and_the_harness_does_them():
    assert calculate("=18000*60/140-800") == 6914 and calculate("=round(10.5)") == 11
    assert calculate("x") == "x" and calculate(5) == 5
    for bad in ("=__import__('os')", "=a+1", "=1+"):
        with pytest.raises(ValueError):
            calculate(bad)


def test_a_check_must_look_like_the_real_services():
    message = {"message_id": "m1", "text": "Please refund loan L-1", "message": {"from": "a@example.test"}}
    samples = [{"tool": "loans_get", "arguments": {"loan_id": "L-1"}, "result": {"loan_id": "L-1", "deposit": 1, "weight": 3}},
               {"tool": "desk_get_message", "arguments": {"message_id": "m1"}, "result": message}]

    def look(check):
        return check_checks({"checks": [fresh(check)]}, rule_ids={"R1"}, about="R1", mold=MOLD, tools=TOOLS, samples=samples)
    good = CHECKS["R1"][0]
    found = look(good | {"world": [good["world"][1]]})[0]  # the event's own record was left out
    assert found["expect"]["calls"][0]["args"] == {"amount": 5000}
    assert found["world"][0]["result"]["weight"] == 3 and found["world"][0]["result"]["deposit"] == 5000
    assert found["world"][1] == {"tool": "desk_get_message", "args": {"message_id": "m1"},
                                 "result": message}
    assert look(good | {"reading": {"injury": "no", "loan_id": "L-1"}})[0]["reading"]["injury"] is False  # the text "no" would count as true in code
    with pytest.raises(ValueError, match="R1 must decide the result of at least one"):
        check_checks({"checks": [fresh(good | {"rules": ["R2"]})]}, rule_ids={"R1", "R2"}, about="R1", mold=MOLD, tools=TOOLS, samples=samples)
    wrong = good | {"deliveries": []}
    both = {"checks": [fresh(good), fresh(wrong)]}
    options = dict(rule_ids={"R1"}, about="R1", mold=MOLD, tools=TOOLS, samples=samples)
    with pytest.raises(ValueError, match="check 2"):
        check_checks(fresh(both), **options)
    assert len(check_checks(fresh(both), **options, keep_good=True)) == 1
    with pytest.raises(ValueError):
        check_checks({"checks": [fresh(wrong)]}, **options, keep_good=True)
    with pytest.raises(ValueError, match="deliveries is empty.*message.created"):
        look(good | {"deliveries": []})
    with pytest.raises(ValueError, match="first delivery must be"):
        look(good | {"deliveries": [decided("approved")]})
    with pytest.raises(ValueError, match="no reading colour"):
        look(CHECKS["R1"][0] | {"reading": {"colour": "red"}})


def test_a_corrected_check_is_accepted_in_both_forms(tmp_path):
    class Again(Provider):
        async def handle_async_request(self, request):
            better = fresh(CHECKS["R1"][0])
            self.asked.append(1)
            content = {"working": "w", "check_is_right": False, "check": {"checks": [better]} if len(self.asked) == 1 else better}
            return httpx2.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}]})
    examiner = Examiner(router_on(store_in(tmp_path), Again()), MOLD, TOOLS, [])
    failed = [Result("R1-1", ["R1"], "plain", False)]
    for _ in range(2):
        right, _, better = asyncio.run(examiner.look_again(fresh(CHECKS["R1"][0]), failed, For()))
        assert right is False and better["expect"]["calls"][0]["args"] == {"amount": 5000}


BROKEN = {
    "the limit is included": ("amount > 12000", "amount >= 12000", "R2"),
    "late days are free": ("- 500 * late", "", "R4"),
    "damage is ignored": ('loan["damaged"]', "False", "R3"),
    "injury is ignored": ('facts["injury"]', "False", "R5"),
    "a rejection pays": ('payload["decision"] != "approved"', "False", "R2"),
    "the request id names the action": ("f\"{case['message_id']}/refund\"", "f\"{ctx._event['request_id']}/refund\"", "R1"),
}


def broken(bug):
    old, new, _ = BROKEN[bug]
    assert GOOD.count(old) == 1
    return GOOD.replace(old, new)


@linux
@pytest.mark.parametrize("bug", [None, *BROKEN])
def test_the_gate_refuses_broken_versions(tmp_path, bug):
    """The same checks release the right code and refuse each planted bug, in the real process behind the real gateway."""
    (tmp_path / "app").mkdir()
    for name in ("__init__.py", "kit.py", "server.py"):
        (tmp_path / "app" / name).write_text((SKELETON / "app" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "app" / "logic.py").write_text(broken(bug) if bug else GOOD, encoding="utf-8")
    ids = {r["id"] for r in MOLD["rules"]}
    checks = {name: [c | {"id": f"{name}-{n}"} for n, c in enumerate(
        check_checks({"checks": fresh(group)}, rule_ids=ids, about=name, mold=MOLD, tools=TOOLS, samples=[]), 1)]
        for name, group in CHECKS.items()}

    async def go():
        gateway = Gateway(router_on(store_in(tmp_path)))
        async with gateway.serving(), Bench(tmp_path, gateway, MOLD, TOOLS, [], "1.0.0") as bench:
            return [await bench.run(c, way) for group in checks.values() for c in group for way in ("plain", "repeat", "fault")]
    results = asyncio.run(go())
    gate = verdict(MOLD, checks, results)
    assert gate["released"] is (bug is None), [(r.check_id, r.way, r.problems, r.private) for r in results if not r.passed]
    if bug:
        assert any(c.startswith(BROKEN[bug][2]) for c in gate["failed_checks"])
    else:
        assert min(gate["runs_of_money_rules"].values()) >= 3 and gate["rules_without_check"] == []


def checked(check, about="R2"):
    return check_checks({"checks": [fresh(check)]}, rule_ids={r["id"] for r in MOLD["rules"]}, about=about, mold=MOLD, tools=TOOLS, samples=[])


def test_a_check_must_state_every_yes_no_fact():
    good = CHECKS["R1"][0]
    assert checked(good, "R1")
    for reading in ({}, {"loan_id": "L-1"}, {"loan_id": "L-1", "injury": None}):
        with pytest.raises(ValueError, match="reading must state as true or false: injury"):
            checked(good | {"reading": reading}, "R1")


def test_while_an_approval_is_open_only_a_quoted_rule_demands_more():
    reply = {"tool": "desk_reply", "args": {"message_id": "m1"}}
    open_case = situation("asked", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000})], [PAY])
    assert checked(open_case) and checked(CHECKS["R2"][1])
    more = fresh(open_case)
    more["expect"]["calls"].append(reply)
    for words in (None, "R2", "every reply is signed by the desk"):  # nothing, too short, not a rule of this mold
        more["expect"]["calls"][1]["demanded_by"] = words
        with pytest.raises(ValueError, match="approval is still open"):
            checked(more)
    more["expect"]["calls"][1]["demanded_by"] = "Above 12000 cents  needs approval"
    assert checked(more)


def test_the_mold_needs_an_order_and_marks_what_nobody_said():
    def verdict_on(**other):
        return check_mold(fresh(MOLD | other), TOOLS, 1, set())
    assert verdict_on() and "R5 | R6 | a person decides" in render(MOLD | {"version": "1", "client": "c", "order_id": "o", "run_id": "r"})
    for order in (None, ["R1"], [*MOLD["order"], "R1"]):
        with pytest.raises(ValueError, match="order must hold each"):
            verdict_on(order=order)
    with pytest.raises(ValueError, match="puts R2 before R5"):
        verdict_on(order_defaults=[{"first": "R2", "then": "R5", "reason": "x"}])


def test_the_report_names_the_rule_and_the_behaviour_but_nothing_of_the_test():
    check = checked(situation("secret title", ["R3"], {"damaged": True, "deposit": 43210}, [(STATUS, {"status": "with_staff"})], [PAY]), "R3")[0] | {"id": "R3-1"}
    result = Result("R3-1", ["R3"], "plain", False,
                    ['the app called desk_set_status({"status": "solved"}), which is not what the rules say', "the app did not call desk_reply",
                     "the app failed: KeyError 'x' in line 80"],
                    ["expected desk_set_status with_staff"], [{"tool": PAY, "arguments": {"loan_id": "L-1", "amount": 43210}}],
                    [{"status": "handled", "summary": "R1: paid 43210 on 2027-01-10 to a@example.test"}])
    text = _report(MOLD, [result], {"R3": [check]}, TOOLS)
    assert "Rule under test: R3" in text and "A damaged tool goes to staff." in text and "R1: paid" in text and "line 80" in text
    assert PAY in text and "an action that these rules require is missing" in text
    for hidden in ("43210", "2027-01-10", "a@example.test", "secret title", "with_staff", "expected", "desk_reply"):
        assert hidden not in text


def test_a_rule_without_a_check_stops_the_release():
    checks = {k: v for k, v in CHECKS.items() if k != "R6"}
    gate = verdict(MOLD, checks, [Result(f"{r}-1", [r], "plain", True) for r in checks])
    assert gate["released"] is False and gate["rules_without_check"] == ["R6"]
    assert verdict(MOLD, {}, [])["released"] is False


# --- the whole way ---------------------------------------------------------------------------------------------------------------
async def build(workdir, builder, models, world, *, until=("live", "failed"), shift=False, change=None, then_change=False, bundled=False):
    """One order through the real front door, with the real pipeline, gateway, app processes and Git."""
    server, task = await world.start()

    def prepare(harness):
        harness.service.processor.builder, harness.service.processor.router.transport = builder, models
        harness.service.processor.bundled = bundled  # the old tests script an examiner that writes its own records
        if change:
            change(harness)
    options = KEYS | dict(pipeline=True, local_world=True, git_remote=str(Path(workdir) / "remotes"))
    try:
        async with running(workdir, make_secret(), settings=options, prepare=prepare) as r:
            store, hook = r.harness.store, r.harness.relay._accept_webhook
            if not store.all("SELECT 1 FROM orders"):
                await r.sim.data("submit_order", world.order())
            order = store.one("SELECT * FROM orders")
            for _ in range(1200):
                status = await r.sim.data("order_status", {"order_id": order["order_id"]})
                if status["state"] in until:
                    break
                await asyncio.sleep(0.05)
            report = await world.shift(lambda request: r.sim.data("deliver", request), order["product_id"], hook) if shift else None
            changed = await world.change(r.sim.data, order["product_id"], minutes=1, webhook=hook) if then_change else None
            running_now = sorted(v for (_, v), app in r.harness.host._apps.items() if app.running) if then_change else None
            export(store, Path(workdir) / "evidence")
            return dict(status=status, report=report, changed=changed, running=running_now,
                        orders=store.all("SELECT * FROM orders ORDER BY created_at"), describe=await r.sim.data("describe"),
                        ledger=store.all("SELECT * FROM ledger ORDER BY rowid"), releases=store.all("SELECT * FROM releases"),
                        calls=store.all("SELECT * FROM model_calls"), questions=store.conversation(order["order_id"]),
                        records=reconcile(store, Path(workdir) / "evidence"), folder=next((Path(workdir) / "orders").iterdir()))
    finally:
        server.should_exit = True
        await task


@linux
def test_one_order_goes_from_discovery_to_a_running_version_and_serves_a_shift(tmp_path):
    """The gate refuses the first version, the builder gets one more issue, and the second version goes live."""
    builder, models, world = ScriptedBuilder(broken("late days are free"), GOOD), ScriptedModels(), RehearsalWorld()
    run = asyncio.run(build(tmp_path, builder, models, world, shift=True))
    assert run["status"]["state"] == "live" and run["status"]["release"] == "1.0.0"
    assert run["describe"]["harnesses"] == ["aider", "direct"] and run["describe"]["models"]
    # The shift: the right payments, nothing twice, everything answered.
    report = run["report"]
    assert report["payments_right"] and report["states_right"] == report["states"], report
    assert report["result"] == "PASS" and report["effects_of_repeats"] == 0
    assert not report["unsigned_replies"] and not report["unanswered"] and not report["late_deliveries"]
    assert set(report["same_id_retries"]) == {"M-1", "M-2", "M-3", "M-4"}
    assert {a["status"] for a in report["answers"].values()} <= {"handled", "deferred"}
    assert all(a["served_by_version"] == "1.0.0" for a in report["answers"].values())
    # The gate and the ledger.
    gates = json.loads((run["folder"] / "gates.json").read_text())
    assert [g["released"] for g in gates] == [False, True] and "R4-1" in gates[0]["failed_checks"]
    release, entries = run["releases"][0], run["ledger"]
    assert world.completed["commit_sha"] == release["commit_sha"] == gates[1]["commit"]
    assert [e["stage"] for e in entries if e["stage"] != "examine"] == [
        "discover", "mold", "plan", "scaffold", "implement", "evaluate", "fix", "evaluate", "deploy"]
    assert sum(e["stage"] == "examine" for e in entries) == len(MOLD["rules"])
    assert any(e["commit_sha"] == release["commit_sha"] and e["stage"] == "fix" for e in entries)
    for entry in entries:
        calls = [c for c in run["calls"] if c["entry_id"] == entry["entry_id"]]
        assert (entry["input_tokens"] or 0) == sum(c["input_tokens"] or 0 for c in calls)
    assert run["records"]["result"] == "PASS"
    # Every commit names its issue and its run.
    git = DirectoryForge(tmp_path / "remotes").git
    log = git.run("log", "--format=%B%x01", "main", cwd=next((tmp_path / "remotes").iterdir()))
    commits = [c for c in log.split("\x01") if c.strip()]
    assert len(commits) == 3 and all(re.search(rf"Issue: #\d+\nRun: {world.run_id}", c) for c in commits)
    # The questions.
    assert 0 < len(world.questions) == len(run["questions"]) <= MAX_QUESTIONS and all(q["why"] for q in run["questions"])


@linux
@pytest.mark.parametrize("repair", [False, True])
def test_invalid_approval_fixtures_cannot_leave_only_the_at_limit_check(tmp_path, repair):
    class ApprovalFixtures(ScriptedModels):
        approval_answers = 0

        def answer(self, prompt):
            if "You test a software product" not in prompt or "for rule R2:" not in prompt:
                return super().answer(prompt)
            self.approval_answers += 1
            checks = fresh(CHECKS["R2"])
            if self.approval_answers == 1:
                for case in checks[1:]:
                    case["world"][0]["result"]["message"]["from"] = "someone.else@example.test"
                return {"checks": checks}
            # The later answer must restore the missing coverage, including on the gate's second examination.
            return {"checks": checks if repair else checks[:1]}

    bypass = GOOD.replace('    if amount > 12000:\n', '    if amount > 12000:\n'
                          '        return finish(ctx, message_id, "with_staff", "", "R2")\n', 1)
    assert bypass != GOOD
    models, world = ApprovalFixtures(), RehearsalWorld()
    run = asyncio.run(build(tmp_path, ScriptedBuilder(GOOD if repair else bypass), models, world))
    gates = json.loads((run["folder"] / "gates.json").read_text())
    refused = json.loads((run["folder"] / "refused-checks.json").read_text())
    assert {r["check"]["title"] for r in refused if r["about"] == "R2"} == {"approved", "rejected"}
    assert any("loses approval coverage" in prompt and "decision approved" in prompt and
               "decision rejected" in prompt for _, prompt in models.seen)
    if repair:
        assert models.approval_answers == 2 and run["status"]["state"] == "live"
        assert gates[-1]["released"] and len(run["releases"]) == 1
    else:
        assert models.approval_answers == 2 * TRIES and run["status"]["state"] == "failed"
        assert not run["releases"] and world.completed is None
        assert all(not gate["released"] and gate["rules_without_check"] == ["R2"] for gate in gates)


@linux
def test_a_change_goes_live_beside_the_old_version_without_losing_a_request(tmp_path):
    """The old version serves during the build, a case that it opened is finished by the new one, and only changed rules get new checks."""
    builder, models, world = ScriptedBuilder(GOOD, CHANGED), ScriptedModels(), RehearsalWorld()
    run = asyncio.run(build(tmp_path, builder, models, world, then_change=True))
    changed = run["changed"]
    assert changed["result"] == "PASS", json.dumps(changed)
    assert [(r["version"], r["state"]) for r in run["releases"]] == [("1.0.0", "retired"), ("1.1.0", "live")] and run["running"] == ["1.1.0"]
    assert world.change_live["commit_sha"] == run["releases"][1]["commit_sha"] != run["releases"][0]["commit_sha"]
    assert changed["answers"]["M-13"]["served_by_version"] == changed["answers"]["M-14 during the change, 0"]["served_by_version"] == "1.0.0"
    assert set(changed["same_id_retries"]) == {"M-13", "M-14 during the change, 0", "M-15"}
    for label, retry in changed["same_id_retries"].items():
        assert changed["answers"][label] == changed["answers"][retry]
    assert changed["answers"]["M-15"]["served_by_version"] == "1.1.0"
    second = [e for e in run["ledger"] if e["order_id"] == run["orders"][1]["order_id"]]
    assert sorted(e["note"][:7] for e in second if e["stage"] == "examine") == ["rule R2", "rule R4"]
    assert {e["stage"] for e in second} == {"mold", "scaffold", "implement", "examine", "evaluate", "deploy"}
    assert run["records"]["result"] == "PASS"
    folders = {f.name: f for f in (tmp_path / "orders").iterdir()}
    results = json.loads((folders[run["orders"][1]["order_id"]] / "results-1.json").read_text())
    assert [r["passed"] for r in results if r["way"] == "handover"] == [True, True]
    new = json.loads((tmp_path / "releases" / run["orders"][0]["product_id"] / "1.1.0" / "mold" / "mold.json").read_text())
    assert [h["version"] for h in new["history"]] == ["1.0.0", "1.1.0"] and new["guards"][0]["limit"] == 15000
    assert [r["text"] for r in new["rules"] if r["id"] in ("R1", "R4")] == [MOLD["rules"][0]["text"], CHANGED_RULES[1]["text"]]


class LiveFormatWorld(RehearsalWorld):
    """The same fictional client, answering in the format that the live world used on 16 December: an envelope, and `personas`."""

    def _handle(self, token, tool, given):
        def envelope(ok, data, error=None):
            return {"ok": ok, "data": data, "error": error, "grade": None}
        try:
            answer = super()._handle(token, tool, given)
        except (ValueError, KeyError) as error:
            return envelope(False, None, {"code": str(error.args[0]), "message": "refused by the stand-in"})
        if tool == "view":
            return envelope(True, {("personas" if k == "people" else k): v for k, v in answer.items()})
        if tool in ("ask_person", "practice_reset", "mark_build_complete", "report_change_live"):
            return envelope(True, answer)
        return envelope(True, {"status": "ok", "replayed": False, "response": answer, "tool": tool})


@linux
def test_the_whole_way_works_with_the_answer_format_of_the_live_world(tmp_path):
    world = LiveFormatWorld()
    run = asyncio.run(build(tmp_path, ScriptedBuilder(GOOD, CHANGED), ScriptedModels(), world, shift=True, then_change=True))
    report = run["report"]
    assert report["payments_right"] and report["states_right"] == report["states"] and report["effects_of_repeats"] == 0, report
    assert run["changed"]["result"] == "PASS", json.dumps(run["changed"])
    assert [(r["version"], r["state"]) for r in run["releases"]] == [("1.0.0", "retired"), ("1.1.0", "live")]
    assert world.questions and run["records"]["result"] == "PASS"


@linux
def test_a_change_that_loses_open_cases_is_refused_and_the_old_version_stays(tmp_path):
    forgetful = CHANGED.replace('f"approval/{', 'f"pending/{')  # passes every other check
    assert forgetful != CHANGED
    builder, world = ScriptedBuilder(GOOD, *(forgetful + f"# {n}\n" for n in range(9))), RehearsalWorld()
    run = asyncio.run(build(tmp_path, builder, ScriptedModels(), world, then_change=True))
    assert run["changed"]["status"]["state"] == "failed" and world.change_live is None
    assert [(r["version"], r["state"]) for r in run["releases"]] == [("1.0.0", "live")] and run["running"] == ["1.0.0"]
    assert run["changed"]["answers"]["M-15"]["served_by_version"] == "1.0.0"
    assert any("version that is live now asked for an approval" in task for stage, task in builder.tasks if stage == "fix")


@linux
def test_the_builder_never_sees_a_check(tmp_path):
    builder, models = ScriptedBuilder(broken("late days are free"), GOOD), ScriptedModels()
    asyncio.run(build(tmp_path, builder, models, RehearsalWorld()))
    stage, task = builder.tasks[1]
    assert stage == "fix" and "R4: 500 cents less" in task and "3500" not in task and "three days late" not in task
    for files in builder.saw:
        assert files == sorted([".gitignore", "README.md", "app/__init__.py", "app/kit.py", "app/logic.py", "app/server.py",
                                "mold/MOLD.md", "mold/conversation.jsonl", "mold/mold.json", "mold/services.md"])
    # The examiner is another model, and it never saw the code.
    examined = [(model, prompt) for model, prompt in models.seen if "You test a software product" in prompt]
    assert {m for m, _ in examined} == {"openai/gpt-oss-120b"} and not any("def handle" in p for _, p in examined)


@linux
def test_nothing_is_released_when_the_gate_keeps_refusing(tmp_path):
    builder = ScriptedBuilder(*(broken("damage is ignored") + f"# {n}\n" for n in range(9)))
    world = RehearsalWorld()
    run = asyncio.run(build(tmp_path, builder, ScriptedModels(), world))
    assert run["status"]["state"] == "failed" and "two corrections did not help with ['R3-1']" in run["status"]["note"]
    assert run["releases"] == [] and world.completed is None and len(builder.tasks) == 3


@linux
def test_a_restart_goes_on_where_the_work_stopped(tmp_path):
    """Stopped while the builder worked. The second process asks nobody again and writes no second mold or repository."""
    class Slow(ScriptedBuilder):
        async def run(self, *_):
            await asyncio.sleep(3600)

    def move(harness):  # the stand-in world comes back on another port; a real one keeps its address
        row = harness.store.one("SELECT order_id, public_json FROM orders")
        if row:
            public = json.loads(row["public_json"])
            public["world"]["mcp_url"] = f"http://127.0.0.1:{world.port}/mcp"
            with harness.store.tx() as db:
                db.execute("UPDATE orders SET public_json=? WHERE order_id=?", (json.dumps(public), row["order_id"]))

    models, world = ScriptedModels(), RehearsalWorld()

    def molds():
        return sum("You write the mold" in prompt for _, prompt in models.seen)
    asyncio.run(build(tmp_path, Slow(), models, world, until=("building",)))
    asked, first = len(world.questions), molds()
    run = asyncio.run(build(tmp_path, ScriptedBuilder(GOOD), models, world, change=move))
    assert run["status"]["state"] == "live" and len(world.questions) == asked and molds() == first == 1
    assert len(list((tmp_path / "remotes").iterdir())) == 1
    assert sum(e["outcome"] == "interrupted" for e in run["ledger"]) >= 1


def test_an_order_without_a_reachable_world_builds_nothing(tmp_path):
    """During Check contract the address is not real (official guide)."""
    async def go():
        async with running(tmp_path, settings=KEYS | {"pipeline": True}) as r:
            order = RehearsalWorld().order()
            await r.sim.data("submit_order", order)
            await asyncio.sleep(0.5)
            return await r.sim.data("order_status", {"order_id": order["order_id"]}), r.harness.store.all("SELECT * FROM ledger")
    status, ledger = asyncio.run(go())
    assert status["state"] == "queued" and "no reachable world" in status["note"] and ledger == []
