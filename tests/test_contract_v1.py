"""The published Factory contract v1 (15 December 2026) and the tutors' rule for retries."""

import asyncio
import json
import time

import httpx2
import pytest
from support import RecordingApp, make_live, new_delivery, new_order, running, signed_headers
from test_final_corrections import with_client

from harness.contracts import DeliverOutput
from harness.store import Store
from harness.world import WorldOutcomeUnknown


def call(tool, arguments, message_id=1):
    return json.dumps({"jsonrpc": "2.0", "id": message_id, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode()


async def send(r, body, webhook_id, *, offset=0, **changes):
    """Signed afresh every time, as Sim Hours does for a retry."""
    return await r.raw(body, signed_headers(r.secret, body, webhook_id=webhook_id, at=time.time() + offset) | changes)


def result(response):
    assert response.status_code == 200, response.text
    return response.json()["result"]["structuredContent"]


def count(r, name):
    """Count how often a tool really runs behind the front door."""
    seen, real = [], getattr(r.harness.service, name)

    def counted(arguments):
        seen.append(arguments)
        return real(arguments)
    setattr(r.harness.service, name, counted)
    return seen


async def live_product(r, version="1"):
    order = new_order()
    product = (await r.sim.data("submit_order", order))["product_id"]
    make_live(r.harness.store, order["order_id"], version)
    return product


# --- Retries with the same webhook-id ----------------------------------------------------------------------
def test_a_retried_order_gets_the_first_result_and_runs_once(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            seen, body = count(r, "submit_order"), call("submit_order", new_order())
            first = await send(r, body, "msg_1", offset=-5)
            again = await send(r, body, "msg_1")
            return first, again, len(seen), r.harness.store.all("SELECT * FROM orders")
    first, again, runs, orders = asyncio.run(go())
    assert result(first) == result(again) and first.json() == again.json()
    assert runs == 1 and len(orders) == 1


def test_a_retried_delivery_gets_the_first_result_and_version(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            seen, product = count(r, "deliver"), await live_product(r)
            body = call("deliver", new_delivery(product))
            first = await send(r, body, "msg_1")
            change = new_order(kind="change", product_id=product)
            await r.sim.data("submit_order", change)
            make_live(r.harness.store, change["order_id"], "2")
            return result(first), result(await send(r, body, "msg_1")), len(seen)
    first, again, runs = asyncio.run(go())
    assert first == again and first["served_by_version"] == "1"
    assert runs == 1 and len(app.seen) == 1


def test_the_first_result_is_returned_even_when_the_state_has_moved_on(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            await r.sim.data("submit_order", order)
            body = call("order_status", {"order_id": order["order_id"]})
            first = result(await send(r, body, "msg_1"))
            r.harness.store.set_order_state(order["order_id"], "discovering")
            return first, result(await send(r, body, "msg_1")), result(await send(r, body, "msg_2"))
    first, again, fresh = asyncio.run(go())
    assert first == again and first["state"] == "queued" and fresh["state"] == "discovering"


def test_simultaneous_retries_wait_for_the_one_that_runs(tmp_path):
    app = RecordingApp(delay=0.5)

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            seen, body = count(r, "deliver"), call("deliver", new_delivery(await live_product(r)))
            answers = await asyncio.gather(*(send(r, body, "msg_1", offset=-i) for i in range(15)))
            return [result(a) for a in answers], len(seen)
    answers, runs = asyncio.run(go())
    assert all(a == answers[0] for a in answers) and answers[0]["status"] == "handled"
    assert runs == 1 and len(app.seen) == 1


def test_the_call_goes_on_when_the_caller_gives_up(tmp_path):
    """The case retries exist for: the connection is lost before the answer arrives."""
    app = RecordingApp(delay=1)

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            seen, body = count(r, "deliver"), call("deliver", new_delivery(await live_product(r)))
            headers = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
            with pytest.raises(httpx2.TimeoutException):
                async with httpx2.AsyncClient(timeout=0.3) as http:
                    await http.post(r.url, content=body, headers=headers | signed_headers(r.secret, body, webhook_id="msg_1"))
            return result(await send(r, body, "msg_1")), len(seen)
    answer, runs = asyncio.run(go())
    assert answer["status"] == "handled" and runs == 1 and len(app.seen) == 1


def test_the_first_result_survives_a_restart(tmp_path):
    app, later = RecordingApp(), RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            body, secret = call("deliver", new_delivery(await live_product(r))), r.secret
            first = result(await send(r, body, "msg_1"))
        async with running(tmp_path, secret, dispatcher=later) as r:
            seen = count(r, "deliver")
            return first, result(await send(r, body, "msg_1")), len(seen)
    first, again, runs = asyncio.run(go())
    assert first == again and runs == 0 and len(app.seen) == 1 and later.seen == []


def test_a_call_cut_off_by_a_restart_is_finished_once_by_its_retry(tmp_path):
    """The id was claimed, but the harness stopped before there was a result."""
    stuck, healthy = RecordingApp(delay=60), RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=stuck) as r:
            body, secret = call("deliver", new_delivery(await live_product(r))), r.secret
            waiting = asyncio.create_task(send(r, body, "msg_1"))
            while not stuck.seen:
                await asyncio.sleep(0.02)
            await r.harness.app.close()
            await asyncio.gather(waiting, return_exceptions=True)
            kept = r.harness.store.one("SELECT result_json FROM webhook_ids WHERE webhook_id='msg_1'")
        async with running(tmp_path, secret, dispatcher=healthy) as r:
            answers = [result(a) for a in await asyncio.gather(*(send(r, body, "msg_1") for _ in range(5)))]
            return kept, answers
    kept, answers = asyncio.run(go())
    assert kept == {"result_json": None}
    assert all(a == answers[0] for a in answers) and answers[0]["status"] == "handled" and len(healthy.seen) == 1


@pytest.mark.parametrize("changes,offset", [({"webhook-signature": "v1,AAAA"}, 0), ({}, -400), ({}, 400)])
def test_a_retry_is_checked_like_any_request(tmp_path, changes, offset):
    """A known id opens nothing: no result is given for a wrong signature or an old timestamp."""
    async def go():
        async with running(tmp_path) as r:
            body = call("submit_order", new_order())
            await send(r, body, "msg_1")
            return await send(r, body, "msg_1", offset=offset, **changes)
    answer = asyncio.run(go())
    assert answer.status_code == 401 and "product_id" not in answer.text


def test_a_webhook_id_cannot_be_reused_for_another_request(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            product = await live_product(r)
            request = new_delivery(product, "req-1")
            first = await send(r, call("deliver", request), "msg_1")
            others = [call("deliver", request | {"request_id": "req-2"}),
                      call("deliver", request | {"payload": {"text": "something else"}}),
                      call("submit_order", new_order("another")),
                      call("describe", {})]
            refused = [(await send(r, body, "msg_1")).status_code for body in others]
            return (refused, result(first), result(await send(r, call("deliver", request), "msg_1")),
                    r.harness.store.order("another"), r.harness.store.all("SELECT reason, count FROM rejections"))
    refused, first, again, other, rejections = asyncio.run(go())
    assert refused == [409] * 4 and len(app.seen) == 1 and other is None
    assert first == again  # the refusals did not disturb the first result
    assert rejections == [{"reason": "webhook-id reused for a different request", "count": 4}]


def test_a_retry_may_carry_a_later_clock_and_fresh_tokens(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            later = order | {"virtual_now": "2030-01-01T09:00:07Z", "world": order["world"] | {"app_token": "fresh-token"}}
            return (await send(r, call("submit_order", order), "msg_1"),
                    await send(r, call("submit_order", later, message_id=2), "msg_1"),
                    r.harness.credentials.get(order["order_id"], "world.app_token"))
    first, again, token = asyncio.run(go())
    assert result(first) == result(again) and token == "app-token-synthetic"
    assert (first.json()["id"], again.json()["id"]) == (1, 2)  # the answer names the message it belongs to


def test_an_error_is_not_kept_as_the_result(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            body = call("order_status", {"order_id": order["order_id"]})
            early = (await send(r, body, "msg_1")).json()["result"]["isError"]
            await r.sim.data("submit_order", order)
            return early, result(await send(r, body, "msg_1"))
    early, late = asyncio.run(go())
    assert early is True and late["state"] == "queued"


def test_business_ids_still_protect_under_new_webhook_ids(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            product, order = await live_product(r), new_order()
            request = new_delivery(product)
            orders = [result(await send(r, call("submit_order", order), f"o{i}")) for i in range(3)]
            return orders, [result(await send(r, call("deliver", request), f"d{i}")) for i in range(3)]
    orders, deliveries = asyncio.run(go())
    assert all(o == orders[0] for o in orders) and all(d == deliveries[0] for d in deliveries) and len(app.seen) == 1


# --- The handshake -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("shared_id", [True, False])
def test_handshake_listing_and_call_work_with_one_id_or_several(tmp_path, shared_id):
    """The contract does not say whether the messages of one call share their webhook-id, so both must work."""
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "sim", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        json.loads(call("describe", {}, message_id=3))]

    async def go():
        async with running(tmp_path) as r:
            return [await send(r, json.dumps(m).encode(), "msg_1" if shared_id else f"msg_{i}")
                    for i, m in enumerate(messages)]
    hello, ready, listing, described = asyncio.run(go())
    assert hello.status_code == 200 and hello.json()["result"]["protocolVersion"] == "2025-06-18"
    assert ready.status_code == 202
    tools = {t["name"]: t["inputSchema"] for t in listing.json()["result"]["tools"]}
    assert {name: set(schema.get("required", [])) for name, schema in tools.items()} == {
        "describe": set(), "order_status": {"order_id"},
        "submit_order": {"order_id", "run_id", "kind", "client_name", "request_text", "world", "virtual_now"},
        "deliver": {"product_id", "request_id", "kind", "virtual_now", "payload"}}
    assert result(described)["contract_version"] == "1"


# --- Fields -------------------------------------------------------------------------------------------------------
def test_release_is_the_version_and_empty_fields_are_left_out(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            query = {"order_id": order["order_id"]}
            before, rejected = await r.sim.data("order_status", query), await r.sim.data("deliver", new_delivery(product))
            make_live(r.harness.store, order["order_id"], "1.0.0")
            return (before, rejected, await r.sim.data("order_status", query),
                    await r.sim.data("submit_order", new_order(kind="change")))
    before, rejected, after, no_product = asyncio.run(go())
    assert after["release"] == "1.0.0"
    for answer in (before, rejected, after, no_product):
        assert None not in answer.values()


def test_a_long_summary_is_shortened_and_the_work_still_counts(tmp_path):
    class Talkative(RecordingApp):
        async def dispatch(self, delivery):
            self.seen.append(delivery)
            return DeliverOutput(request_id="", status="handled", served_by_version=None, summary="x" * 5000)
    app = Talkative()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            return await r.sim.data("deliver", new_delivery(await live_product(r)))
    answer = asyncio.run(go())
    assert answer["status"] == "handled" and len(answer["summary"]) == 2000 and len(app.seen) == 1


def test_the_published_world_object_is_kept_without_its_secrets(tmp_path):
    world = {"mcp_url": "https://sim.invalid/api/mcp/runs/r1", "factory_token": "eyJfactory.synthetic",
             "app_token": "eyJapp.synthetic", "webhook_secret": "whsec_c3ludGhldGljMQ==",
             "inbound_url": "https://sim.invalid/api/hooks/runs/r1", "inbound_secret": "whsec_c3ludGhldGljMg==",
             "expires_at": "2026-12-15T12:00:00+00:00"}
    secret = {"factory_token", "app_token", "webhook_secret", "inbound_secret"}

    async def go():
        async with running(tmp_path) as r:
            order = new_order(world=world, model_gateway=None)
            await r.sim.data("submit_order", order)
            stored = json.loads(r.harness.store.order(order["order_id"])["public_json"])["world"]
            return stored, {name: r.harness.credentials.get(order["order_id"], f"world.{name}") for name in secret}
    stored, kept = asyncio.run(go())
    assert kept == {name: world[name] for name in secret}
    assert {k: v for k, v in stored.items() if k not in secret} == {k: v for k, v in world.items() if k not in secret}
    files = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and "credentials" not in p.name)
    assert not [name for name in secret if world[name].encode() in files]


# --- Events -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,first,second,repeat", [
    ("ticket.created", {"ticket_id": "T1", "order_id": "O1"}, {"ticket_id": "T1", "order_id": "O1"}, True),
    ("ticket.created", {"ticket_id": "T1", "order_id": "O1"}, {"ticket_id": "T2", "order_id": "O1"}, False),
    ("schedule.packing_report", {"job": "packing_report", "week": "2026-W51"},
     {"job": "packing_report", "week": "2026-W51"}, True),
    ("schedule.packing_report", {"job": "packing_report", "week": "2026-W51"},
     {"job": "packing_report", "week": "2026-W52"}, False),
    ("schedule.daily_summary", {"job": "daily_summary"}, {"job": "daily_summary"}, False),  # may be another day's
])
def test_a_repeat_under_a_new_request_id_is_recognised(tmp_path, kind, first, second, repeat):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            product = await live_product(r)
            for payload in (first, second):
                await r.sim.data("deliver", new_delivery(product, kind=kind, payload=payload))
    asyncio.run(go())
    assert [d.duplicate_event for d in app.seen] == [False, repeat]


# --- Control operations --------------------------------------------------------------------------------------------------
def test_mark_build_complete_is_repeated_after_a_lost_answer(tmp_path):
    async def work(world, client):
        world.fail = 1
        await client.call("mark_build_complete", {"order_id": "o", "release": {"version": "1"}})
        return world.names
    assert with_client(tmp_path, work, role="factory") == ["mark_build_complete"] * 2


def test_report_change_live_is_still_sent_once(tmp_path):
    async def work(world, client):
        world.fail = 1
        for _ in range(2):
            with pytest.raises(WorldOutcomeUnknown):
                await client.call("report_change_live", {"order_id": "o", "version": "2"})
        return world.names
    assert with_client(tmp_path, work, role="factory") == ["report_change_live"]


# --- Older databases ---------------------------------------------------------------------------------------------------------
def test_a_version_2_database_gains_webhook_results(tmp_path):
    path = tmp_path / "s.sqlite3"
    store = Store(path)
    with store.tx() as db:  # back to the second layout, with one id from then
        db.execute("ALTER TABLE webhook_ids DROP COLUMN request_hash")
        db.execute("ALTER TABLE webhook_ids DROP COLUMN result_json")
        db.execute("INSERT INTO webhook_ids VALUES ('old', 1, 'then')")
        db.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
    store.close()
    store = Store(path)
    assert store.claim_webhook_id("old", 2, "a") == {"conflict": False, "result": None}
    store.keep_webhook_result("old", {"n": 1})
    store.keep_webhook_result("old", {"n": 2})
    assert store.claim_webhook_id("old", 3, "a") == {"conflict": False, "result": {"n": 1}}
    assert store.claim_webhook_id("old", 3, "b")["conflict"]
    assert store.one("SELECT value FROM meta WHERE key='schema_version'")["value"] == "3"
