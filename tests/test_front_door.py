import asyncio
import time

import pytest
from support import RecordingApp, make_live, new_delivery, new_order, rehearse, running


def test_local_rehearsal_calls_every_tool(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            return await rehearse(r.url, r.secret)
    report = asyncio.run(go())
    assert report["result"] == "PASS", report


class SlowBuild:
    def __init__(self):
        self.started = []

    async def process(self, order_id):
        self.started.append(order_id)
        await asyncio.sleep(30)


def test_submit_order_answers_while_the_build_runs(tmp_path):
    build = SlowBuild()

    async def go():
        async with running(tmp_path, processor=build) as r:
            order = new_order()
            started = time.monotonic()
            await r.sim.data("submit_order", order)
            took = time.monotonic() - started
            await asyncio.sleep(0.5)
            status = await r.sim.data("order_status", {"order_id": order["order_id"]})
            return took, status, order["order_id"]
    took, status, order_id = asyncio.run(go())
    assert took < 5 and build.started == [order_id] and status["state"] == "queued"


def test_repeated_orders_are_one_order(tmp_path):
    build = SlowBuild()

    async def go():
        async with running(tmp_path, processor=build) as r:
            order = new_order()
            answers = await asyncio.gather(*(r.sim.data("submit_order", order) for _ in range(10)))
            changed = await r.sim.data("submit_order", order | {"request_text": "something else"})
            await asyncio.sleep(0.5)
            stored = r.harness.store.order(order["order_id"])
            return answers + [changed], r.harness.store.all("SELECT * FROM products"), stored, order
    answers, products, stored, order = asyncio.run(go())
    assert all(a == answers[0] for a in answers)
    assert len(products) == 1 and len(build.started) == 1
    assert stored["request_text"] == order["request_text"]


def test_an_order_without_a_build_is_never_live(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            await asyncio.sleep(0.5)
            return (await r.sim.data("order_status", {"order_id": order["order_id"]}),
                    await r.sim.data("deliver", new_delivery(product)))
    status, answer = asyncio.run(go())
    assert status == {"state": "queued", "stage": "awaiting_pipeline",
                      "note": "No build pipeline is installed yet.", "release": None}
    assert answer["status"] == "rejected" and answer["served_by_version"] is None


def test_bad_calls_are_errors_and_never_echo_tokens(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            broken = new_order()
            del broken["client_name"]
            return (await r.sim.call("submit_order", broken), await r.sim.call("order_status", {"order_id": "nope"}),
                    await r.sim.data("submit_order", new_order(kind="change", product_id="prd-unknown")),
                    await r.sim.data("submit_order", new_order(kind="change")))
    broken, unknown, change, no_product = asyncio.run(go())
    assert broken.is_error and "client_name" in broken.content[0].text and "synthetic" not in broken.content[0].text
    assert unknown.is_error
    assert change["accepted"] is False and no_product["accepted"] is False


def test_unpublished_fields_are_kept_without_their_secrets(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order(brand_new_field=1)
            order["world"] |= {"webhook_secret": "wh-secret-value", "inbound_url": "https://example.invalid/in",
                               "inbound_secret": "in-secret-value"}
            await r.sim.data("submit_order", order)
            return (r.harness.store.order(order["order_id"])["public_json"],
                    r.harness.credentials.get(order["order_id"], "world.inbound_secret"))
    public, secret = asyncio.run(go())
    assert "brand_new_field" in public and "https://example.invalid/in" in public
    assert "secret-value" not in public and "token-synthetic" not in public and secret == "in-secret-value"


async def live_product(r):
    order = new_order()
    product = (await r.sim.data("submit_order", order))["product_id"]
    make_live(r.harness.store, order["order_id"])
    return product


def test_repeated_request_returns_the_first_result_and_version(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            product = await live_product(r)
            request = new_delivery(product)
            first = await r.sim.data("deliver", request)
            # A second version goes live; the stored answer must still name the first.
            change = new_order(kind="change", product_id=product)
            await r.sim.data("submit_order", change)
            make_live(r.harness.store, change["order_id"], "2")
            repeated = await r.sim.data("deliver", request)
            return first, repeated, await r.sim.data("deliver", new_delivery(product))
    first, repeated, fresh = asyncio.run(go())
    assert first == repeated and first["served_by_version"] == "1" and first["status"] == "handled"
    assert fresh["served_by_version"] == "2" and len(app.seen) == 2


def test_simultaneous_repeats_run_the_app_once(tmp_path):
    app = RecordingApp(delay=0.5)

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            request = new_delivery(await live_product(r))
            return await asyncio.gather(*(r.sim.data("deliver", request) for _ in range(15)))
    answers = asyncio.run(go())
    assert len(app.seen) == 1 and all(a == answers[0] for a in answers)


def test_slow_app_gets_deferred_before_the_deadline_then_finishes(tmp_path):
    app = RecordingApp(delay=3)

    async def go():
        async with running(tmp_path, dispatcher=app, deadline=2.0) as r:
            product = await live_product(r)
            request = new_delivery(product)
            started = time.monotonic()
            first = await r.sim.data("deliver", request)
            took = time.monotonic() - started
            await asyncio.sleep(2.5)
            row = r.harness.store.delivery(product, request["request_id"])
            return first, took, await r.sim.data("deliver", request), row
    first, took, repeated, row = asyncio.run(go())
    assert first["status"] == "deferred" and took < 2.0
    assert repeated == first and row["state"] == "done" and '"handled"' in row["outcome_json"]
    assert len(app.seen) == 1


def test_failed_delivery_is_retried_in_the_background(tmp_path):
    app = RecordingApp(failures=1)

    async def go():
        async with running(tmp_path, dispatcher=app, deadline=1.0) as r:
            product = await live_product(r)
            request = new_delivery(product)
            first = await r.sim.data("deliver", request)
            for _ in range(80):
                row = r.harness.store.delivery(product, request["request_id"])
                if row["state"] == "done":
                    break
                await asyncio.sleep(0.1)
            return first, row
    first, row = asyncio.run(go())
    assert first["status"] == "deferred" and row["state"] == "done" and row["attempts"] == 2


def test_same_event_under_a_new_request_is_flagged(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            product = await live_product(r)
            for _ in range(2):
                await r.sim.data("deliver", new_delivery(product, payload={"event_id": "evt-1"}))
    asyncio.run(go())
    assert [d.duplicate_event for d in app.seen] == [False, True]


def test_same_request_id_on_two_products_is_two_requests(tmp_path):
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            for product in [await live_product(r), await live_product(r)]:
                await r.sim.data("deliver", new_delivery(product, "req-1"))
    asyncio.run(go())
    assert len(app.seen) == 2


@pytest.mark.parametrize("deadline,budget", [(60, 50), (120, 110), (5, 4)])
def test_answer_budget_stays_inside_the_deadline(tmp_path, deadline, budget):
    async def go():
        async with running(tmp_path, deadline=deadline) as r:
            return r.harness.service.answer_budget_s("any")
    assert asyncio.run(go()) == budget
