"""Regression tests for the two last M1 corrections. Run against commit 4ff6bb2 first; see evidence/m1-final/."""

import asyncio
import contextlib
import json

import mcp_types as types
import pytest
import uvicorn
from mcp.server.lowlevel import Server
from support import RecordingApp, free_port, make_live, new_delivery, new_order, running

from harness.world import RetryPolicy, WorldClient, WorldError, WorldOutcomeUnknown

FAST = RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02, call_timeout_s=3)
TEXT = {"text": {"type": "string"}}
KEY = {"idempotency_key": {"type": "string"}}
READ, WRITE = types.ToolAnnotations(read_only_hint=True), types.ToolAnnotations(read_only_hint=False)


class World:
    """Counts what reached it. `fail` calls do their work and then report an outage; `hang` calls never answer."""

    tools = {
        # scenario services
        "refund_keyed": (TEXT | KEY, None), "refund_unmarked": (TEXT, None), "refund_marked": (TEXT, WRITE),
        "case_read": ({}, READ), "case_unmarked": ({}, None),
        # Factory control operations, with the fields the contract publishes
        "view": ({}, None), "practice_reset": ({}, None),
        "ask_person": ({"persona_id": {"type": "string"}, "question": {"type": "string"}}, None),
        "mark_build_complete": ({"order_id": {"type": "string"}, "release": {"type": "object"}}, None),
        "report_change_live": ({"order_id": {"type": "string"}, "version": {"type": "string"}}, None),
    }

    def __init__(self):
        self.calls, self.fail, self.hang = [], 0, False

        async def list_tools(ctx, params):
            return types.ListToolsResult(tools=[
                types.Tool(name=n, input_schema={"type": "object", "properties": p}, annotations=a)
                for n, (p, a) in self.tools.items()])

        async def call_tool(ctx, params):
            self.calls.append((params.name, params.arguments or {}))
            if self.hang:
                await asyncio.sleep(30)
            if self.fail:
                self.fail -= 1
                return types.CallToolResult(is_error=True, content=[types.TextContent(type="text", text="503")])
            return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps({"n": len(self.calls)}))])

        self.app = Server("world", on_list_tools=list_tools, on_call_tool=call_tool).streamable_http_app(
            json_response=True, stateless_http=True, host="0.0.0.0")

    @property
    def names(self):
        return [name for name, _ in self.calls]


@contextlib.asynccontextmanager
async def world_running():
    world, port = World(), free_port()
    server = uvicorn.Server(uvicorn.Config(world.app, port=port, log_level="warning", timeout_graceful_shutdown=1))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        yield world, f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


def order_in(url, **fields):
    order = new_order(**fields)
    return order | {"world": order["world"] | {"mcp_url": url}}


def with_client(tmp_path, work, role="app", **options):
    async def go():
        async with world_running() as (world, url), running(tmp_path) as r:
            order = order_in(url)
            await r.sim.data("submit_order", order)
            client = WorldClient.for_order(r.harness.store, r.harness.credentials, order["order_id"], role,
                                           retry=FAST, **options)
            return await work(world, client)
    return asyncio.run(go())


# --- 1. Scenario changes ------------------------------------------------------------------------------
@pytest.mark.parametrize("tool", ["refund_unmarked", "refund_marked"])
def test_a_change_that_cannot_carry_a_key_is_never_sent(tmp_path, tool):
    async def work(world, client):
        with pytest.raises(WorldError):
            await client.call(tool, {"text": "x"})
        with pytest.raises(WorldError):
            await client.call(tool, {"text": "x"}, idempotency_key="k")
        with pytest.raises((WorldError, TypeError)):  # the old way around the protection
            await client.call(tool, {"text": "x"}, read_only=True)
        return world.calls
    assert with_client(tmp_path, work) == []


def test_calling_a_change_a_read_does_not_help(tmp_path):
    async def work(world, client):
        for tool in ("refund_marked", "refund_keyed"):
            with pytest.raises(WorldError):
                await client.call(tool, {"text": "x"})
        return world.calls
    assert with_client(tmp_path, work, reads={"refund_marked", "refund_keyed"}) == []


def test_reads_work_without_a_key_and_are_repeated(tmp_path):
    async def work(world, client):
        for tool in ("case_read", "case_unmarked"):
            world.fail = 1
            await client.call(tool)
        return world.names
    assert with_client(tmp_path, work, reads={"case_unmarked"}) == ["case_read"] * 2 + ["case_unmarked"] * 2


def test_control_operations_need_no_key_and_get_none(tmp_path):
    async def work(world, client):
        await client.call("view")
        await client.call("practice_reset")
        await client.call("practice_reset")  # a real second reset, not a remembered one
        await client.call("ask_person", {"persona_id": "p", "question": "q?"})
        await client.call("mark_build_complete", {"order_id": "o", "release": {"version": "1"}})
        return world.calls
    calls = with_client(tmp_path, work, role="factory")
    assert [name for name, _ in calls] == ["view", "practice_reset", "practice_reset", "ask_person", "mark_build_complete"]
    assert not any("idempotency" in field for _, arguments in calls for field in arguments)


class Asks:
    """A build step that asks one question and may then fail for another reason."""

    def __init__(self, fail_after=0):
        self.harness, self.fail_after, self.runs = None, fail_after, 0

    async def process(self, order_id):
        self.runs += 1
        while self.harness is None:  # the worker may start before the test has the harness in hand
            await asyncio.sleep(0.02)
        client = WorldClient.for_order(self.harness.store, self.harness.credentials, order_id, "factory", retry=FAST)
        await client.call("ask_person", {"persona_id": "p", "question": "q?"})
        if self.runs <= self.fail_after:
            raise RuntimeError("synthetic failure after the question")


def question_story(tmp_path, step, *, fail=0, hang=False, seconds=3.5):
    """Submit an order, let the worker retry, restart the harness, and let it retry again."""
    async def go():
        async with world_running() as (world, url):
            world.fail, world.hang = fail, hang
            async with running(tmp_path, processor=step) as r:
                step.harness = r.harness
                order, secret = order_in(url), r.secret
                await r.sim.data("submit_order", order)
                await asyncio.sleep(1.5 if hang else seconds)
            world.hang = False
            again = Asks()
            async with running(tmp_path, secret, processor=again) as r:
                again.harness = r.harness
                await asyncio.sleep(1.5)
                store = r.harness.store
                return (world.names, store.all("SELECT state, last_error FROM pending_work WHERE kind='order'")[0],
                        store.all("SELECT action, state FROM business_actions"), store.order(order["order_id"]))
    return asyncio.run(go())


def test_an_uncertain_control_operation_is_not_repeated_by_the_worker_or_a_restart(tmp_path):
    names, work, actions, order = question_story(tmp_path, Asks(), fail=1)
    assert names == ["ask_person"]
    assert work["state"] == "failed" and "outcome unknown" in work["last_error"]
    assert actions == [{"action": "ask_person", "state": "started"}]  # kept for a person or M2 to look at
    assert order["state"] == "failed" and "outcome" in order["note"]


def test_a_control_operation_cut_off_by_a_stop_is_not_repeated(tmp_path):
    names, work, actions, _ = question_story(tmp_path, Asks(), hang=True)
    assert names == ["ask_person"]
    assert work["state"] == "failed" and actions == [{"action": "ask_person", "state": "started"}]


def test_a_repeated_build_step_reuses_the_answer_it_already_has(tmp_path):
    names, work, actions, _ = question_story(tmp_path, Asks(fail_after=1), seconds=4)
    assert names == ["ask_person"]
    assert work["state"] == "done" and actions == [{"action": "ask_person", "state": "done"}]


def test_a_delivery_with_an_uncertain_outcome_is_kept_but_not_run_again(tmp_path):
    class Uncertain(RecordingApp):
        async def dispatch(self, delivery):
            self.seen.append(delivery)
            raise WorldOutcomeUnknown("refund: it may have been carried out")
    app, later = Uncertain(), RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app, deadline=1.0) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            request, secret = new_delivery(product), r.secret
            first = await r.sim.data("deliver", request)
            await asyncio.sleep(4)
        async with running(tmp_path, secret, dispatcher=later) as r:
            await asyncio.sleep(1)
            return (first, await r.sim.data("deliver", request), r.harness.store.delivery(product, request["request_id"]),
                    r.harness.store.one("SELECT state, last_error FROM pending_work WHERE kind='delivery'"))
    first, repeated, row, work = asyncio.run(go())
    assert len(app.seen) == 1 and later.seen == []
    assert first["status"] == "deferred" and repeated == first
    assert row["state"] == work["state"] == "failed" and "outcome unknown" in work["last_error"]


def test_a_keyed_change_is_still_repeated_by_the_worker_with_the_same_key(tmp_path):
    class Refunds:
        harness = None

        async def process(self, order_id):
            client = WorldClient.for_order(self.harness.store, self.harness.credentials, order_id, "app", retry=FAST)
            await client.call("refund_keyed", {"text": "x"}, idempotency_key="ticket-1:refund")

    async def go():
        async with world_running() as (world, url):
            step = Refunds()
            async with running(tmp_path, processor=step) as r:
                step.harness, world.fail = r.harness, 4  # more than one round of retries
                await r.sim.data("submit_order", order_in(url))
                await asyncio.sleep(4)
                return world.calls, r.harness.store.one("SELECT state FROM pending_work")["state"]
    calls, state = asyncio.run(go())
    assert len(calls) == 5 and {a["idempotency_key"] for _, a in calls} == {"ticket-1:refund"} and state == "done"


# --- 2. The run a delivery belongs to --------------------------------------------------------------------
def run_of(r, product, request):
    return r.harness.store.delivery(product, request["request_id"])["run_id"]


def test_a_queued_order_does_not_move_deliveries_to_its_run(tmp_path):
    slow = RecordingApp(delay=1.5)

    async def go():
        async with running(tmp_path, dispatcher=slow) as r:
            first_order = new_order(run_id="run-one")
            product = (await r.sim.data("submit_order", first_order))["product_id"]
            early = new_delivery(product, "before-any-release")
            await r.sim.data("deliver", early)
            make_live(r.harness.store, first_order["order_id"], "1")

            in_flight = new_delivery(product, "in-flight")
            waiting = asyncio.create_task(r.sim.data("deliver", in_flight))
            while not slow.seen:
                await asyncio.sleep(0.02)
            change = new_order(kind="change", product_id=product, run_id="run-two")
            await r.sim.data("submit_order", change)  # queued, nothing released
            await waiting
            slow.delay = 0
            approval = new_delivery(product, "approval", kind="approval.decided", payload={"event_id": "evt-1"})
            await r.sim.data("deliver", approval)
            secret = r.secret
        async with running(tmp_path, secret, dispatcher=slow) as r:
            after_restart = new_delivery(product, "after-restart")
            await r.sim.data("deliver", after_restart)
            while_queued = {d["request_id"]: run_of(r, product, d) for d in (early, in_flight, approval, after_restart)}
            make_live(r.harness.store, change["order_id"], "2")
            released = new_delivery(product, "after-release")
            await r.sim.data("deliver", released)
            repeated = [await r.sim.data("deliver", d) for d in (in_flight, approval)]
            return while_queued, run_of(r, product, released), [run_of(r, product, d) for d in (in_flight, approval)], repeated
    while_queued, released, kept, repeated = asyncio.run(go())
    assert while_queued == dict.fromkeys(["before-any-release", "in-flight", "approval", "after-restart"], "run-one")
    assert released == "run-two"
    assert kept == ["run-one", "run-one"] and [a["served_by_version"] for a in repeated] == ["1", "1"]


def test_a_change_within_the_same_run_changes_nothing(tmp_path):
    async def go():
        async with running(tmp_path, dispatcher=RecordingApp()) as r:
            order = new_order(run_id="run-one")
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"], "1")
            change = new_order(kind="change", product_id=product, run_id="run-one")
            await r.sim.data("submit_order", change)
            requests = [new_delivery(product, "a"), new_delivery(product, "b")]
            await r.sim.data("deliver", requests[0])
            make_live(r.harness.store, change["order_id"], "2")
            await r.sim.data("deliver", requests[1])
            return [run_of(r, product, d) for d in requests]
    assert asyncio.run(go()) == ["run-one", "run-one"]


def test_a_change_queued_before_the_first_release_does_not_move_deliveries_either(tmp_path):
    async def go():
        async with running(tmp_path, dispatcher=RecordingApp()) as r:
            product = (await r.sim.data("submit_order", new_order(run_id="run-one")))["product_id"]
            await r.sim.data("submit_order", new_order(kind="change", product_id=product, run_id="run-two"))
            request = new_delivery(product)
            await r.sim.data("deliver", request)
            return run_of(r, product, request)
    assert asyncio.run(go()) == "run-one"
