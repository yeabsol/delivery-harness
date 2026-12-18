"""What the Halden runs and rehearsal L taught, now in the shared code: the world's envelope, its people, interviews side by side,
and checks that contradict the rules or each other. The fixture holds the real checks of rehearsal L, a fictional client."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from mcp import types
from support import free_port

from harness.checks import Result, check_checks, conflict, fill, impossible, money_tools, same_shape
from harness.discovery import TOPICS, Discovery, Findings, people, unanswered, unsettled
from harness.gateway import LiveWorld, NotNow, Refusal
from harness.pipeline import Pipeline, _settled
from harness.routing import For
from harness.store import Store
from harness.world import DEFAULT_TRANSIENT, RetryPolicy, WorldClient, WorldError, WorldOutcomeUnknown, _opened, _Refused, _Rejected

L = json.loads((Path(__file__).parent / "fixtures" / "rehearsal_l.json").read_text(encoding="utf-8").replace("deposit-approvals", "deposit-desk"))
for _guard in L["mold"]["guards"]:  # from before this field; the channel is the one of juniper_logic.py
    _guard["approval_route"] = {"channel": "deposit-desk"}
MOLD, TOOLS, SAMPLES = L["mold"], L["tools"], L["samples"]
SAVED = {c["id"]: c for group in L["checks"].values() for c in group if not c.get("builtin")}
MONEY = money_tools(TOOLS, MOLD)


def saved(name, **changes):
    return json.loads(json.dumps(SAVED[name] | changes))


def with_l901_sender(check):
    """A coherent synthetic counterpart for tests about timing, rather than the archived ana/L-901 mismatch."""
    check = json.loads(json.dumps(check))
    assert check["reading"]["loan_id"] == "L-901"
    message = next(w["result"] for w in check["world"] if w["tool"] == "desk_get_message")
    message["message"]["from"] = "bo@example.test"
    message["text"] = "I returned the tile cutter, loan L-901. Please refund the deposit."
    return check


def look(*checks, about="R4", **options):
    return check_checks({"checks": list(checks)}, rule_ids={r["id"] for r in MOLD["rules"]}, about=about, mold=MOLD, tools=TOOLS,
                        samples=SAMPLES, **options)


# --- checks ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,about,reason", [
    ("R10-1", "R10", "loans_refund_deposit of 18000 is above the limit 12000"),
    ("R8-1", "R8", "end as solved and as with_staff"),
    ("R8-3", "R8", "end as solved and as with_staff"),
])
def test_the_three_checks_that_blocked_rehearsal_l_are_refused(name, about, reason):
    with pytest.raises(ValueError, match=reason):
        look(saved(name), about=about)


def test_saved_rehearsal_l_checks_are_revalidated_against_fixture_consistency():
    other_failures = {"R10-1", "R8-1", "R8-3", "R9-1"}  # Checked by the regressions specific to those rules.
    accepted, inconsistent = [], set()
    for name in sorted(SAVED.keys() - other_failures):
        check = saved(name)
        if name in {"R2-1", "R2-2"}:
            # Q5 requires determining whether the sender identifies a unique loan. It does not forbid a lookup.
            with pytest.raises(ValueError, match="cited rules do not forbid loans_get"):
                look(saved(name), about="R2")
            check["expect"]["never"].remove("loans_get")
        if name in {"R6-2", "R7-3"}:
            check["rules"].append("R9")
        if name == "R7-3":
            check["expect"]["never"].remove("desk_reply")
            check["expect"]["never_at"] = [{"event": 1, "tools": ["desk_reply"]}]
        about = name.partition("-")[0]
        try:
            accepted += look(check, about=about if about in check["rules"] else check["rules"][0], others=accepted)
        except ValueError as error:
            assert re.search("different business record|owns the target record|disagree about the business record", str(error)), (name, error)
            inconsistent.add(name)
    assert {c["id"] for c in accepted} == {"R2-1", "R2-2"}
    assert inconsistent == SAVED.keys() - other_failures - {"R2-1", "R2-2"}


def test_a_payment_above_the_limit_needs_the_request_and_the_approval():
    right = saved("R4-1")
    assert impossible(right, MOLD) == []
    for wrong in (saved("R4-1", deliveries=right["deliveries"][:1]),
                  saved("R4-1", expect=right["expect"] | {"calls": [c for c in right["expect"]["calls"] if c["tool"] != "chat_request_approval"]})):
        assert "needs chat_request_approval" in impossible(wrong, MOLD)[0]
    rejected = saved("R4-1")
    rejected["deliveries"][1]["payload"]["decision"] = "rejected"
    assert impossible(rejected, MOLD)
    small = saved("R4-1")
    small["expect"]["calls"][0]["args"]["amount"] = 15000
    assert impossible(small, MOLD) == ["loans_refund_deposit of 18000 is more than the approval of 15000 allows"]
    assert impossible(saved("R5-2"), MOLD) == []  # exactly the limit
    # A changed client limit makes an old check of an unchanged rule impossible.
    lower = MOLD | {"guards": [MOLD["guards"][0] | {"limit": 10000}]}
    assert impossible(saved("R5-2"), lower)


def test_two_states_need_the_words_of_a_rule():
    check = saved("R8-1")
    check["expect"]["calls"][1]["demanded_by"] = "because staff look at it first"
    with pytest.raises(ValueError, match="same record is expected to end"):
        look(check, about="R8")
    # The words name the state, but not that it comes before the other one.
    check["expect"]["calls"][1]["demanded_by"] = "set the message to with_staff and call the member"
    with pytest.raises(ValueError, match="same record is expected to end"):
        look(check, about="R8")
    other = with_l901_sender(saved("R8-2"))  # two records may end differently
    other["expect"]["calls"].append({"tool": "desk_set_status", "args": {"message_id": "P-2", "status": "solved"}})
    assert look(other, about="R8")


def test_checks_of_one_situation_must_agree():
    asks = look(with_l901_sender(saved("R4-2")))[0]
    silent = with_l901_sender(saved("R4-2", id="R9-9", expect={"calls": [], "never": ["chat_request_approval", "loans_refund_deposit"]}))
    assert "R4-2 expects chat_request_approval and check R9-9 forbids it" in conflict(silent, asks, MOLD, MONEY)
    with pytest.raises(ValueError, match="One of the two is wrong"):
        look(silent, others=[asks])
    less = with_l901_sender(saved("R4-2", id="R4-8"))
    less["expect"]["calls"][0]["args"]["amount"] = 17500
    assert "different payments or requests" in conflict(less, asks, MOLD, MONEY)
    # Before the decision the longer check must agree about the request itself; what follows the decision may differ.
    long = look(with_l901_sender(saved("R4-1")))[0]
    short = saved("R4-1", id="R4-7", deliveries=long["deliveries"][:1], world=long["world"], expect={"calls": [], "never": ["loans_refund_deposit"]})
    assert "only one of" in conflict(short, long, MOLD, MONEY)
    short["expect"] = {"calls": long["expect"]["calls"][:1], "never": ["loans_refund_deposit", "desk_reply"]}
    assert conflict(short, long, MOLD, MONEY) is None
    # Another day, record or fact is another situation.
    assert conflict(saved("R4-2", id="x", deliveries=[silent["deliveries"][0] | {"now": "2027-06-01T12:00:00+00:00"}], expect=silent["expect"]), asks, MOLD, MONEY) is None
    assert conflict(silent | {"reading": silent["reading"] | {"injury_mentioned": True}}, asks, MOLD, MONEY) is None


def test_a_check_that_is_left_out_is_recorded_with_its_reason():
    refused = []
    good = look(with_l901_sender(saved("R4-2")), saved("R10-1", rules=["R4"]), keep_good=True, refused=refused)
    assert [c["id"] for c in good] == ["R4-2"]
    assert [r["check"]["id"] for r in refused] == ["R10-1"] and "above the limit" in refused[0]["problems"][0]
    with pytest.raises(ValueError):  # a rule never loses its last check this way
        look(saved("R10-1"), about="R10", keep_good=True)


def test_after_a_change_an_outdated_check_has_no_say_about_new_ones():
    checks = {"R4": [saved("R4-1"), saved("R4-3")], "R5": [saved("R5-2")]}  # R4-3 and R5-2 are decided by R5
    assert len(_settled(checks, MOLD, set())) == 3
    changed = MOLD | {"changed_rules": ["R5"], "removed_rules": []}
    assert [c["id"] for c in _settled(checks, changed, set())] == ["R4-1"]
    assert [c["id"] for c in _settled(checks, changed, {"R5"})] == ["R4-1", "R5-2"]


def test_a_doubtful_check_has_no_say_until_it_was_looked_at_again(tmp_path, monkeypatch):
    seen = {}

    class Again:
        def __init__(self, *_):
            pass

        async def look_again(self, check, failed, call, second, others):
            seen[check["id"]] = [c["id"] for c in others]
            return True, "right", None
    monkeypatch.setattr("harness.pipeline.Examiner", Again)
    checks = {"R4": [saved("R4-1"), saved("R4-2"), saved("R4-3")]}
    results = [Result(name, ["R4"], "plain", name == "R4-3") for name in ("R4-1", "R4-2", "R4-3")]
    pipeline = object.__new__(Pipeline)
    pipeline.router = None
    asyncio.run(pipeline._look_again(MOLD, Findings(), checks, results, [], For()))
    assert seen == {"R4-1": ["R4-3"], "R4-2": ["R4-1", "R4-3"]}


def test_records_under_their_own_ids_are_compared_like_a_list():
    real = {"id": "HO-1", "lines": {"L1": {"sku": "A", "paid": 100, "refunded": 0}, "SHIP": {"sku": "SHIP", "paid": 5, "refunded": 0}}}
    given = {"id": "HO-2", "lines": {"L7": {"sku": "B", "paid": 900}}}
    fill(real, given)
    assert given == {"id": "HO-2", "lines": {"L7": {"sku": "B", "paid": 900}}}
    assert same_shape(real, given) == ["lines.L7.refunded is missing"]
    same = {"id": "HO-1", "lines": {"L1": {"paid": 900}}}
    fill(real, same)
    assert same == {"id": "HO-1", "lines": {"L1": {"sku": "A", "paid": 900, "refunded": 0}}}
    assert same_shape({"ticket": {"id": 1}}, {}) == ["ticket is missing"]


# --- the world's answers -------------------------------------------------------------------------------------------------------
def envelope(response, *, ok=True, status="ok", error=None):
    return {"ok": ok, "data": {"status": status, "replayed": False, "response": response, "tool": "t"}, "error": error, "grade": None}


def test_the_envelope_of_the_live_world_is_opened():
    assert _opened(envelope({"order": {"id": "o"}}), DEFAULT_TRANSIENT) == {"order": {"id": "o"}}
    assert _opened({"ok": True, "data": {"personas": []}, "error": None}, DEFAULT_TRANSIENT) == {"personas": []}
    for plain in ({"loan_id": "L"}, {"ok": True}, [1], "text", None, {"ok": "yes", "data": 1}):
        assert _opened(plain, DEFAULT_TRANSIENT) == plain


@pytest.mark.parametrize("answer,kind,code", [
    ({"ok": False, "data": None, "error": {"code": "out_of_stock", "message": "none left"}}, _Rejected, "out_of_stock"),
    (envelope({"code": "exceeds_remaining"}, status="error"), _Rejected, "exceeds_remaining"),
    (envelope(None, status="refused"), _Rejected, "refused"),
    (envelope({}, ok=False), _Rejected, "refused"),
    (envelope({}, status="unavailable"), _Refused, "unavailable"),
    ({"ok": False, "data": None, "error": "503 from the service"}, _Refused, "503"),
])
def test_a_failure_inside_the_envelope_is_never_a_success(answer, kind, code):
    with pytest.raises(kind, match=code):
        _opened(answer, DEFAULT_TRANSIENT)


class EnvelopeWorld:
    """One reading and one changing service over real MCP, with the envelope of the live world."""

    def __init__(self, *answers):
        self.answers, self.keys = list(answers), []

    async def list(self, context, params):
        return types.ListToolsResult(tools=[
            types.Tool(name="order_get", input_schema={"type": "object", "properties": {"id": {"type": "string"}}}),
            types.Tool(name="refund", input_schema={"type": "object", "properties": {"idempotency_key": {"type": "string"}}})])

    async def call(self, context, params):
        self.keys.append((params.arguments or {}).get("idempotency_key"))
        body = self.answers.pop(0)
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(body))], structured_content=body)


def through(world, work):
    import uvicorn
    from mcp.server import Server

    async def go():
        port = free_port()
        app = Server("w", on_list_tools=world.list, on_call_tool=world.call).streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0")
        server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(.01)
        try:
            return await work(LiveWorld(WorldClient(f"http://127.0.0.1:{port}/mcp", "synthetic", "app", reads={"order_get"},
                                                    retry=RetryPolicy(attempts=2, base_delay_s=.01)), None))
        finally:
            server.should_exit = True
            await task
    return asyncio.run(go())


def test_a_generated_app_gets_the_services_own_answer_and_its_refusals():
    world = EnvelopeWorld(envelope({"order": 1}), {"ok": False, "data": None, "error": {"code": "out_of_stock", "message": 'the "last" one'}})

    async def work(live):
        assert await live.look("order_get", {"id": "o"}) == {"order": 1}
        with pytest.raises(Refusal) as error:
            await live.act("refund", {}, "case/refund")
        assert error.value.code == "out_of_stock"
    through(world, work)


def test_an_outage_inside_the_envelope_is_repeated_with_the_same_key():
    down = envelope({}, status="unavailable")
    world = EnvelopeWorld(down, envelope({"done": True}), down, down)

    async def work(live):
        assert await live.act("refund", {}, "a") == {"done": True}
        with pytest.raises(NotNow):
            await live.act("refund", {}, "b")
    through(world, work)
    assert world.keys == ["a", "a", "b", "b"]


# --- interviews ------------------------------------------------------------------------------------------------------------------
def test_people_are_found_in_every_known_place():
    team = [{"id": "ann"}, {"id": "ben"}]
    for view in ({"people": team}, {"personas": team}, {"ok": True, "data": {"personas": team}}):
        assert [p["id"] for p in people(view)] == ["ann", "ben"]
    assert people(None) == people({}) == people({"data": 1}) == []


class Talk:
    """People who need a moment to answer."""

    def __init__(self, fail=()):
        self.fail, self.busy, self.together, self.asked = dict(fail), {}, 0, []

    async def call(self, tool, arguments):
        person, question = arguments["persona_id"], arguments["question"]
        assert not self.busy.get(person), "one person got two questions at a time"
        self.busy[person] = True
        self.together = max(self.together, sum(self.busy.values()))
        await asyncio.sleep(.02)
        self.busy[person] = False
        self.asked.append((person, question))
        if question in self.fail:
            raise self.fail[question]
        return {"answer": f"{person} on {question}"}


def desk(tmp_path, client, router=None, team=3, **options):
    store = Store(tmp_path / "s" / "a.sqlite3")
    found = Findings(view={"personas": [{"id": f"p{n}", "suggested_questions": ["a", "b"]} for n in range(team)]})
    order = {"order_id": "o", "run_id": "r", "product_id": "p", "client_name": "c", "request_text": "t"}
    return store, Discovery(store, router, client, order, For(), found, lambda _: None, **options)


def test_people_are_asked_side_by_side_and_one_question_at_a_time(tmp_path):
    talk = Talk()
    store, discovery = desk(tmp_path, talk)
    asyncio.run(discovery.survey())
    assert talk.together == 3 and len(store.conversation("o")) == 6
    assert [q for p, q in talk.asked if p == "p1"] == ["a", "b"]
    assert all(r["answer"] == f"{r['person']} on {r['question']}" for r in store.conversation("o"))


def test_questions_on_their_way_count_towards_the_official_limit(tmp_path):
    talk = Talk()
    store, discovery = desk(tmp_path, talk, team=8, reserve=53)  # 60 - 53: seven may be asked
    asyncio.run(discovery.survey())
    assert len(talk.asked) == len(store.conversation("o")) == 7


def test_one_lost_answer_does_not_cut_off_the_others(tmp_path):
    talk = Talk({"a": WorldOutcomeUnknown("lost")})
    store, discovery = desk(tmp_path, talk)
    asyncio.run(discovery.survey())
    rows = store.conversation("o")
    assert len(rows) == 6 and sum(unanswered(r) for r in rows) == 3

    class Broken(Talk):
        async def call(self, tool, arguments):
            if arguments["persona_id"] == "p0":
                raise RuntimeError("broken")
            return await super().call(tool, arguments)
    store, discovery = desk(tmp_path / "2", Broken())
    with pytest.raises(RuntimeError):
        asyncio.run(discovery.survey())
    assert len(store.conversation("o")) == 4


def test_an_unanswered_question_settles_no_topic_and_open_topics_reach_the_mold(tmp_path):
    prompts = []

    class Scripted:
        async def complete_json(self, stage, prompt, check, **_):
            prompts.append(prompt)
            settled = dict.fromkeys(TOPICS, "Q2")
            if "You prepare the specification" in prompt:
                return check({"topics": settled | {"T5": "Q1", "T9": "NOBODY KNOWS"}, "ask": [], "look": []})
            return {"rules": []} if stage == "mold" else []
    store, discovery = desk(tmp_path, Talk({"a": WorldError("no")}), Scripted(), team=1)

    async def go():
        await discovery.survey()
        await discovery.interview()
        return await discovery.make_mold("1.0.0")
    mold = asyncio.run(go())
    assert [unanswered(r) for r in store.conversation("o")] == [True, False]
    assert mold["unsettled_topics"] == [TOPICS["T5"], TOPICS["T9"]]
    assert discovery.findings.topics["T5"] == "NOT SETTLED: Q1 got no answer that can be used"
    open_topics = next(p for p in prompts if "You write the mold" in p).partition("NOT SETTLED WHEN THE QUESTIONS ENDED")[2]
    assert all("\n- " + TOPICS[t] in open_topics for t in ("T5", "T9"))
    assert unsettled({"T1": "ASK", "T2": "Q4", "T3": "page TASKS", "x": "ASK"}) == ["T1"]
