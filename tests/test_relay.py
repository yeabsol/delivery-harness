"""The Relay transport against an imitated relay. The loop, the tools and their answers follow the published contract.

The contract does not show which fields of a `call` hold the tool and its inputs. The two layouts below are
invented, and only these tests declare them as verified. The harness itself knows none yet and refuses calls.
"""

import asyncio
import contextlib
import json
import logging
import os
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import mcp_types as types
import pytest
import uvicorn
from mcp.server.lowlevel import Server
from support import RecordingApp, free_port, make_live, make_secret, new_delivery, new_order, signed_headers, wait_http

from harness.config import Settings
from harness.pipeline import Pipeline
from harness.relay import RECOVERY_TIMEOUT_S, Relay, RelayInbox, RelayRefused, read_call, shape
from harness.server import Harness
from harness.store import Store
from harness.world import WorldClient

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
KEY = "swrelay.v1.synthetic-relay-key-0001"


def call(tool, arguments):
    """The published fields of a call."""
    return {"tool": tool, "args": arguments}


LIMITS = {"describe": 5, "submit_order": 10, "order_status": 5}


def when(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


class FakeRelay:
    """Offers a message again when it is not acknowledged, like the real one, but sooner."""

    def __init__(self, reoffer_s=0.5, latency_s=0.0):
        self.latency_s, self.deliver_limit_s = latency_s, 60
        self.reoffer_s, self.queue, self.acked, self.replies, self.keys = reoffer_s, {}, set(), [], []
        self.lose_replies = self.refuse_replies = self.lose_acks = self.down = 0
        self.settled, self.before_ack, self.polls, self.headers = {}, None, 0, []
        self.port = free_port()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/api/mcp/relay"

    def offer(self, message_id, kind="call", age_s=0.0, **fields):
        """The same fields as in the real health check. `deadline_ms` and `delivery` are not described, so nothing reads them."""
        if kind == "health":
            fields = call("describe", {}) | fields
        tool = fields.get("tool")
        limit = LIMITS.get(tool, 5) if isinstance(tool, str) and tool != "deliver" else self.deliver_limit_s
        sent = time.time() - age_s
        self.queue[message_id] = [0.0, {"message_id": message_id, "run_id": None, "kind": kind, "sent_at": when(sent),
                                       "deadline": when(sent + limit), "deadline_ms": 1, "delivery": 1} | fields]

    async def answer(self, message_id, seconds=10):
        for _ in range(int(seconds * 50)):
            if message_id in self.settled:
                return self.settled[message_id]
            await asyncio.sleep(0.02)
        raise TimeoutError(f"no reply to {message_id}")

    async def _tool(self, name, arguments):
        if name == "endpoint_inbox_next":
            self.polls += 1
            for _ in range(10):
                for message_id, entry in self.queue.items():
                    if message_id not in self.acked and time.monotonic() >= entry[0]:
                        entry[0] = time.monotonic() + self.reoffer_s
                        return {"item": entry[1]}
                await asyncio.sleep(0.02)
            return {"item": None}
        await asyncio.sleep(self.latency_s)
        message_id = arguments["message_id"]
        if name == "endpoint_inbox_ack":
            if self.before_ack:
                self.before_ack(message_id)
            if self.lose_acks:
                self.lose_acks -= 1
                raise RuntimeError("synthetic loss")
            fresh = message_id not in self.acked
            self.acked.add(message_id)
            return {"acked": fresh}
        assert set(arguments) in ({"message_id", "output"}, {"message_id", "error"})
        if self.refuse_replies:
            self.refuse_replies -= 1
            raise RuntimeError("synthetic refusal")
        self.replies.append(arguments)
        status = "duplicate" if message_id in self.settled else "accepted" if message_id in self.queue else "unknown"
        self.settled.setdefault(message_id, {k: v for k, v in arguments.items() if k != "message_id"})
        if self.lose_replies:  # received, but the harness never hears of it
            self.lose_replies -= 1
            await asyncio.sleep(30)
        return {"status": status}

    def app(self):
        async def list_tools(ctx, params):
            return types.ListToolsResult(tools=[types.Tool(name=n, input_schema={"type": "object"}) for n in
                                                ("endpoint_inbox_next", "endpoint_inbox_ack", "endpoint_reply")])

        async def call_tool(ctx, params):
            try:
                data = await self._tool(params.name, params.arguments or {})
            except RuntimeError as error:
                return types.CallToolResult(is_error=True, content=[types.TextContent(type="text", text=str(error))])
            return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(data))])
        inner = Server("relay", on_list_tools=list_tools, on_call_tool=call_tool).streamable_http_app(
            streamable_http_path="/api/mcp/relay", json_response=True, stateless_http=True, host="0.0.0.0")

        async def door(scope, receive, send):
            if scope["type"] == "http":
                headers = {k.decode(): v.decode() for k, v in scope["headers"]}
                self.headers.append(headers)
                if headers.get("authorization") != f"Bearer {KEY}":
                    await send({"type": "http.response.start", "status": 401, "headers": []})
                    return await send({"type": "http.response.body", "body": b"{}"})
            return await inner(scope, receive, send)
        return door

    @contextlib.asynccontextmanager
    async def running(self):
        server = uvicorn.Server(uvicorn.Config(self.app(), port=self.port, log_level="critical", timeout_graceful_shutdown=1))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        try:
            yield self
        finally:
            server.should_exit = True
            await task


@contextlib.asynccontextmanager
async def harness_on(relay, workdir, *, secret=None, deadline=60.0, key=KEY, key_file=None, settings=None, **options):
    secret = secret or make_secret()
    harness = Harness(Settings(port=free_port(), workdir=Path(workdir), registration_secret=secret, deliver_deadline_s=deadline,
                               relay_url=relay.url, relay_key=key, relay_key_file=key_file, **(settings or {})), **options)
    harness.relay.base_pause_s, relay.deliver_limit_s = 0.05, deadline
    task = asyncio.create_task(harness.serve())
    try:
        await wait_http(f"http://127.0.0.1:{harness.settings.port}/healthz")
        yield harness
    finally:
        harness.server.should_exit = True
        await task


async def live_product(relay, harness):
    order = new_order()
    relay.offer(f"m-{order['order_id']}", **call("submit_order", order))
    product = (await relay.answer(f"m-{order['order_id']}"))["output"]["product_id"]
    make_live(harness.store, order["order_id"], "1.0.0")
    return product


async def until(check, seconds=10):
    for _ in range(int(seconds * 50)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise TimeoutError


# --- Health and the four tools ------------------------------------------------------------------------------
def test_health_is_answered_with_describe(tmp_path):
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path):
            started = time.monotonic()
            relay.offer("m1", kind="health")
            return relay, await relay.answer("m1"), time.monotonic() - started
    relay, answer, took = asyncio.run(go())
    assert answer["output"]["contract_version"] == "1" and answer["output"]["name"] and took < 5
    assert relay.acked == {"m1"}
    assert all(h["authorization"] == f"Bearer {KEY}" and "webhook-signature" not in h for h in relay.headers)


def test_the_four_tools_work_over_the_relay(tmp_path):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            order = new_order()
            relay.offer("describe", **call("describe", {}))
            relay.offer("order", **call("submit_order", order))
            accepted = (await relay.answer("order"))["output"]
            make_live(harness.store, order["order_id"], "1.0.0")
            relay.offer("status", **call("order_status", {"order_id": order["order_id"]}))
            request = new_delivery(accepted["product_id"], kind="ticket.created", payload={"ticket_id": "T1", "order_id": "O1"})
            relay.offer("deliver", **call("deliver", request))
            return (request, accepted, (await relay.answer("describe"))["output"],
                    (await relay.answer("status"))["output"], (await relay.answer("deliver"))["output"])
    request, accepted, described, status, delivered = asyncio.run(go())
    assert described["contract_version"] == "1" and accepted["accepted"] is True and status["release"] == "1.0.0"
    assert delivered["request_id"] == request["request_id"] and delivered["served_by_version"] == "1.0.0"
    assert len(app.seen) == 1


def test_a_call_that_cannot_be_answered_gets_a_code(tmp_path, caplog):
    caplog.set_level(logging.INFO)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path):
            relay.offer("unknown-order", **call("order_status", {"order_id": "nope"}))
            relay.offer("no-tool", surprise={"hidden": "customer words"})
            relay.offer("new-kind", kind="something")
            relay.offer("probe", kind="probe", request={"hidden": "customer words"})  # must be {status, body}, never describe
            return [await relay.answer(m) for m in ("unknown-order", "no-tool", "new-kind", "probe")]
    codes = [a["error"]["code"] for a in asyncio.run(go())]
    assert codes == ["invalid_call", "unrecognized_call", "unknown_kind", "probe_not_supported"]
    assert "surprise: {hidden: str}" in caplog.text and "customer words" not in caplog.text


# --- Reading the call ----------------------------------------------------------------------------------------
def test_the_recorded_health_check_has_the_fields_we_send_in_tests():
    """Compares this file's relay with the real message of 15 December, so the tests cannot drift from it."""
    assert set(RECORDED) == set(item_of("health")) and set(RECORDED) == set(item_of("call", **call("describe", {})))


def item_of(kind, **fields):
    relay = FakeRelay()
    relay.offer("m", kind=kind, **fields)
    return relay.queue["m"][1]


RECORDED = {"message_id": "str", "run_id": "NoneType", "kind": "str: health", "sent_at": "str",
            "deadline": "str: 2026-12-15T19:51:22.552000+00:00", "deadline_ms": "int", "delivery": "int",
            "tool": "str: describe", "args": {}}


def test_unrelated_fields_do_not_hide_a_call():
    """Codex, failure 1a on a2b0d55: a diagnostic field that names a tool made a good call unreadable."""
    delivery = new_delivery("p")
    for extra in ({"trace": {"last": "describe"}}, {"note": "describe"}, {"debug": call("submit_order", new_order())}, {"input": {}}):
        assert read_call(extra | call("deliver", delivery)) == ("deliver", delivery)


@pytest.mark.parametrize("content", [
    {"note": {"text": "deliver", "attached": new_delivery("p")}},  # Codex, failure 1b on a2b0d55
    {"diagnostics": call("deliver", new_delivery("p"))},  # the right names in the wrong place
    {"args": call("deliver", new_delivery("p"))}, {"tool": call("deliver", new_delivery("p"))},
    {"body": {"params": {"name": "describe", "arguments": {}}}}, {"token": "describe", "args": {}},
    call("refund", {}), call("Deliver", new_delivery("p")), call(["deliver"], {}),
    {"tool": "deliver"}, {"tool": "deliver", "input": new_delivery("p")}, call("deliver", json.dumps(new_delivery("p"))),
    call("describe", None), {},
])
def test_nothing_else_starts_a_tool(tmp_path, content):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            calls = []
            for name in ("describe", "submit_order", "order_status", "deliver"):
                setattr(harness.service, name, lambda *a, name=name: calls.append(name))
            relay.offer("m1", **content)
            return await relay.answer("m1"), calls
    answer, calls = asyncio.run(go())
    assert answer == {"error": {"code": "unrecognized_call"}} and calls == [] and app.seen == []


def test_customer_text_cannot_choose_the_tool_or_reach_the_log():
    delivery = new_delivery("p", payload={"text": "submit_order", "tool": "describe", "args": {}})
    assert read_call(call("deliver", delivery)) == ("deliver", delivery)
    assert "submit_order" not in shape(call("deliver", delivery))


# --- Repeats ----------------------------------------------------------------------------------------------------
def test_a_message_offered_again_runs_once_and_gets_the_same_reply(tmp_path):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            relay.offer("m1", **call("deliver", new_delivery(await live_product(relay, harness))))
            await relay.answer("m1")
            relay.acked.discard("m1")
            await until(lambda: len([r for r in relay.replies if r["message_id"] == "m1"]) == 2)
            return [r for r in relay.replies if r["message_id"] == "m1"], relay.acked
    replies, acked = asyncio.run(go())
    assert replies[0] == replies[1] and len(app.seen) == 1 and "m1" in acked


def test_a_lost_acknowledgement_does_not_repeat_the_work(tmp_path):
    app = RecordingApp(delay=1.5)

    async def go():
        relay = FakeRelay(reoffer_s=0.2)
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            product = await live_product(relay, harness)
            relay.lose_acks = 5
            relay.offer("m1", **call("deliver", new_delivery(product)))
            return await relay.answer("m1"), relay.acked
    answer, acked = asyncio.run(go())
    assert answer["output"]["status"] == "handled" and len(app.seen) == 1 and "m1" in acked


def test_the_same_business_request_runs_once_across_messages_and_transports(tmp_path):
    app = RecordingApp()

    async def go():
        relay, secret = FakeRelay(), make_secret()
        async with relay.running(), harness_on(relay, tmp_path, secret=secret, dispatcher=app) as harness:
            import httpx2
            request, order = new_delivery(await live_product(relay, harness)), new_order()
            for i in range(3):
                relay.offer(f"d{i}", **call("deliver", request))
                relay.offer(f"o{i}", **call("submit_order", order))
            answers = [(await relay.answer(f"d{i}"))["output"] for i in range(3)]
            orders = [(await relay.answer(f"o{i}"))["output"] for i in range(3)]
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "deliver", "arguments": request}}).encode()
            headers = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
            async with httpx2.AsyncClient() as http:
                url = f"http://127.0.0.1:{harness.settings.port}/mcp"
                unsigned = await http.post(url, content=body, headers=headers)
                https = await http.post(url, content=body, headers=headers | signed_headers(secret, body))
            return answers, orders, unsigned.status_code, https.json()["result"]["structuredContent"]
    answers, orders, unsigned, https = asyncio.run(go())
    assert all(a == https for a in answers) and all(o == orders[0] for o in orders) and len(app.seen) == 1
    assert unsigned == 401  # the HTTPS door still asks for a signature


# --- Lost replies, crashes and reconnection ----------------------------------------------------------------------
def test_a_lost_reply_is_sent_again_without_repeating_the_work(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.relay.CALL_TIMEOUT_S", 0.5)
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            product = await live_product(relay, harness)
            relay.lose_replies, relay.refuse_replies = 1, 1
            relay.offer("m1", **call("deliver", new_delivery(product)))
            await until(lambda: harness.inbox.message("m1") and harness.inbox.message("m1")["settled_as"])
            return [r for r in relay.replies if r["message_id"] == "m1"], harness.inbox.message("m1")
    replies, row = asyncio.run(go())
    assert len(replies) == 2 and replies[0] == replies[1] and len(app.seen) == 1
    assert row["settled_as"] == "duplicate" and row["item_json"] is None


def test_a_message_is_on_disk_before_it_is_acknowledged(tmp_path):
    seen = []

    async def go():
        relay = FakeRelay()

        def look(message_id):
            reader = RelayInbox(tmp_path / "state" / "relay_inbox.sqlite3")  # what a restarted process would find
            seen.append(reader.message(message_id) is not None)
            reader.close()
        relay.before_ack = look
        async with relay.running(), harness_on(relay, tmp_path):
            relay.offer("m1", **call("submit_order", new_order()))
            await relay.answer("m1")
    asyncio.run(go())
    assert seen and all(seen)


def test_a_crash_after_the_acknowledgement_loses_nothing(tmp_path):
    """Acknowledged messages are never offered again, so only the stored copy can bring them back."""
    stuck, healthy = RecordingApp(delay=60), RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running():
            async with harness_on(relay, tmp_path, dispatcher=stuck) as harness:
                product = await live_product(relay, harness)
                relay.offer("m1", **call("deliver", new_delivery(product)))
                await until(lambda: stuck.seen and "m1" in relay.acked)
            assert "m1" not in relay.settled
            async with harness_on(relay, tmp_path, dispatcher=healthy):
                return await relay.answer("m1")
    answer = asyncio.run(go())
    assert answer["output"]["status"] == "handled" and len(healthy.seen) == 1


@pytest.mark.skipif(os.name == "nt", reason="uses SIGKILL")
def test_a_process_killed_at_the_acknowledgement_answers_after_its_restart(tmp_path):
    order = new_order()

    async def go():
        relay, killed = FakeRelay(), []
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(Path(__file__).parent.parent / "src"), "PORT": str(free_port()),
               "SIMHOURS_WORKDIR": str(tmp_path), "HARNESS_RELAY_URL": relay.url, "SIMHOURS_RELAY_KEY": KEY}

        def start():
            return subprocess.Popen([sys.executable, "-m", "harness"], env=env, stderr=subprocess.PIPE, text=True)

        def kill(message_id):
            if not killed:
                killed.append(message_id)
                process.kill()
                process.wait()
        relay.before_ack = kill  # the relay takes the acknowledgement, but the harness is gone
        async with relay.running():
            process = start()
            relay.offer("m1", **call("submit_order", order))
            await until(lambda: killed)
            logs = [process.communicate()[1]]
            unanswered = "m1" not in relay.settled and "m1" in relay.acked
            process = start()
            try:
                return unanswered, await relay.answer("m1", seconds=20), logs
            finally:
                process.kill()
                logs.append(process.communicate()[1])
    unanswered, answer, logs = asyncio.run(go())
    assert unanswered and answer["output"]["accepted"] is True
    store = Store(tmp_path / "state" / "harness.sqlite3")
    assert [o["order_id"] for o in store.all("SELECT order_id FROM orders")] == [order["order_id"]]
    assert "picked up again" in logs[1] and KEY not in "".join(logs) and "token-synthetic" not in "".join(logs)


def test_a_reply_that_was_stored_is_sent_after_a_restart(tmp_path):
    later = RecordingApp()

    async def go():
        relay = FakeRelay()
        inbox = RelayInbox(tmp_path / "state" / "relay_inbox.sqlite3")
        inbox.keep("m1", "call", {"message_id": "m1", "kind": "call", **call("deliver", new_delivery("p"))})
        inbox.keep_reply("m1", {"output": {"request_id": "r", "status": "handled", "summary": "from before"}})
        inbox.close()
        relay.offer("m1")
        relay.acked.add("m1")
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=later) as harness:
            return await relay.answer("m1"), harness.store.all("SELECT * FROM deliveries")
    answer, deliveries = asyncio.run(go())
    assert answer["output"]["summary"] == "from before"
    assert later.seen == [] and deliveries == []  # the tool did not run a second time


def test_an_unexpected_error_is_tried_again(tmp_path):
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            real, calls = harness.service.submit_order, []

            def unlucky(order):
                calls.append(order)
                if len(calls) == 1:
                    raise OSError("synthetic disk problem")
                return real(order)
            harness.service.submit_order = unlucky
            relay.offer("m1", **call("submit_order", new_order()))
            return await relay.answer("m1"), len(calls)
    answer, calls = asyncio.run(go())
    assert answer["output"]["accepted"] is True and calls == 2


def test_the_harness_reconnects_when_the_relay_comes_back(tmp_path):
    async def go():
        relay = FakeRelay()
        async with harness_on(relay, tmp_path):  # the relay is not there yet
            await asyncio.sleep(0.3)
            for message_id in ("m1", "m2"):
                async with relay.running():
                    relay.offer(message_id, kind="health")
                    await relay.answer(message_id)
                await asyncio.sleep(0.2)
            return relay.settled
    assert len(asyncio.run(go())) == 2


# --- Deadlines -------------------------------------------------------------------------------------------------------
def test_a_slow_delivery_does_not_hold_up_other_messages(tmp_path):
    app = RecordingApp(delay=3)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            relay.offer("slow", **call("deliver", new_delivery(await live_product(relay, harness))))
            await until(lambda: app.seen)
            relay.offer("m1", kind="health")
            await relay.answer("m1", seconds=2)
            return "slow" in relay.settled
    assert asyncio.run(go()) is False


@pytest.mark.parametrize("age,longest", [(0, 5), (2.5, 2.5), (4.5, 0.5)])  # 5 s after sending; or at once
def test_the_deadline_counts_from_the_sending_time(tmp_path, age, longest):
    """With a 5 s limit the harness answers within 4 s of sending. A late message never gets the full time again."""
    app = RecordingApp(delay=2 if age > 4 else 10)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app, deadline=5.0) as harness:
            product, request = await live_product(relay, harness), new_delivery("later")
            request["product_id"] = product
            started = time.monotonic()
            relay.offer("m1", age_s=age, **call("deliver", request))
            first, took = await relay.answer("m1"), time.monotonic() - started
            if age > 4:  # the work goes on, and a retry gets the first answer
                await until(lambda: harness.store.delivery(product, request["request_id"])["state"] == "done")
            relay.offer("m2", **call("deliver", request))
            return first, took, await relay.answer("m2"), harness.store.delivery(product, request["request_id"])
    first, took, retry, row = asyncio.run(go())
    assert first["output"]["status"] == "deferred" and first["output"]["served_by_version"] == "1.0.0"
    assert took < longest and (took > 3 or age)
    assert retry == first and len(app.seen) == 1
    if age > 4:
        assert json.loads(row["outcome_json"])["status"] == "handled"


@pytest.mark.parametrize("kind,age,limit", [("call", 59.15, 60), ("health", 4.6, 5)])
def test_a_reply_at_the_last_moment_is_still_in_time(tmp_path, kind, age, limit):
    """Codex, failure 2 on a2b0d55: replies after 61.22 s of 60 and 5.49 s of 5. Every call to the relay takes 0.25 s."""
    app = RecordingApp(delay=2)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            product = await live_product(relay, harness)
            relay.latency_s = 0.25
            sent = time.time() - age
            relay.offer("m1", kind=kind, age_s=age, **(call("deliver", new_delivery(product)) if kind == "call" else {}))
            answer = await relay.answer("m1")
            took = time.time() - sent
            await until(lambda: "m1" in relay.acked)  # sent first, but not waited for
            return answer, took
    answer, took = asyncio.run(go())
    assert "output" in answer and took < limit


def test_a_lost_acknowledgement_or_reply_is_repeated_within_the_deadline(tmp_path):
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path):
            relay.lose_acks, relay.refuse_replies = 1, 2
            started = time.monotonic()
            relay.offer("m1", kind="health")
            await relay.answer("m1")
            return time.monotonic() - started
    assert asyncio.run(go()) < 5


def test_a_silent_relay_call_leaves_time_for_a_second_try(tmp_path):
    """The first reply gets no answer at all. The second one must go out before the 5 s are over."""
    async def go():
        relay, real, silent = FakeRelay(), FakeRelay._tool, []

        async def tool(name, arguments):
            if name == "endpoint_reply" and not silent:
                silent.append(1)
                await asyncio.sleep(30)
            return await real(relay, name, arguments)
        relay._tool = tool
        async with relay.running(), harness_on(relay, tmp_path):
            started = time.monotonic()
            relay.offer("m1", kind="health")
            await relay.answer("m1")
            return time.monotonic() - started
    assert asyncio.run(go()) < 5


def test_health_is_answered_within_a_second_when_new_connections_are_slow(tmp_path, monkeypatch):
    """16 December 2026: opening a connection took 2.4 s, so every answer to a health check came too late."""
    monkeypatch.setattr("harness.relay.WARM_EVERY_S", 0.5)

    async def go():
        relay, app, opened = FakeRelay(), FakeRelay.app, {}

        def slow_to_open():
            inner = app(relay)

            async def door(scope, receive, send):
                if scope["type"] == "http" and tuple(scope["client"]) not in opened:
                    opened[tuple(scope["client"])] = True
                    await asyncio.sleep(2.4)
                return await inner(scope, receive, send)
            return door
        relay.app = slow_to_open
        async with relay.running(), harness_on(relay, tmp_path):
            await until(lambda: relay.polls > 2, 20)
            await asyncio.sleep(3.5)
            times = []
            for number in range(3):
                started = time.monotonic()
                relay.offer(f"h{number}", kind="health")
                await relay.answer(f"h{number}")
                times.append(time.monotonic() - started)
                await asyncio.sleep(0.5)
            return times
    assert max(asyncio.run(go())) < 1


def test_a_silent_acknowledgement_does_not_hold_up_a_health_answer(tmp_path):
    async def go():
        relay, real = FakeRelay(), FakeRelay._tool

        async def tool(name, arguments):
            if name == "endpoint_inbox_ack":
                await asyncio.sleep(30)
            return await real(relay, name, arguments)
        relay._tool = tool
        async with relay.running(), harness_on(relay, tmp_path):
            started = time.monotonic()
            relay.offer("m1", kind="health")
            await relay.answer("m1")
            return time.monotonic() - started
    assert asyncio.run(go()) < 1


class Clocked:
    """A relay worker whose calls are noted, with the time that was left. `answers` says what each call meets."""

    def __init__(self, tmp_path, left_s, answers=()):
        self.due, self.calls, self.answers = time.time() + left_s, [], list(answers)
        self.inbox = RelayInbox(tmp_path / "inbox.sqlite3")
        self.relay = Relay("http://127.0.0.1:1", lambda: KEY, None, self.inbox, base_pause_s=0.02)
        self.relay._send = self.send
        self.inbox.keep("m1", "health", {"message_id": "m1", "kind": "health", "deadline": when(self.due)} | call("describe", {}))
        self.inbox.keep_reply("m1", {"output": {"stored": "first answer"}})

    async def send(self, tool, arguments, timeout_s, *, fresh):
        self.calls.append((tool, self.due - time.time(), timeout_s, fresh, arguments))
        answer = self.answers.pop(0) if self.answers and tool == "endpoint_reply" else None
        if answer == "silent":
            await asyncio.sleep(timeout_s)
            raise TimeoutError
        if answer == "refused":
            raise RelayRefused("synthetic")
        return {"acked": True} if tool == "endpoint_inbox_ack" else {"status": answer or "accepted"}

    def run(self):
        asyncio.run(self.relay._handle("m1"))
        return [c for c in self.calls if c[0] == "endpoint_inbox_ack"], [c for c in self.calls if c[0] == "endpoint_reply"]


@pytest.mark.parametrize("left_s", [0.12, 0.5, 1.4, 3.0])
def test_no_relay_call_may_take_longer_than_the_time_left(tmp_path, left_s):
    """Codex on c0f4376: with 120 ms left, the reply got 10 s."""
    acks, replies = Clocked(tmp_path, left_s).run()
    assert len(acks) == len(replies) == 1
    for _, left, timeout, _, _ in acks + replies:
        assert 0 < timeout <= left + 0.02  # the clock runs on between the two readings


def test_after_the_deadline_only_the_stored_reply_is_sent_by_the_recovery(tmp_path):
    """Codex on c0f4376: after the deadline, the acknowledgement and the reply got 10 s."""
    worker = Clocked(tmp_path, -1, ["expired"])
    worker.relay._answer = None  # would fail if a tool were run
    acks, replies = worker.run()
    assert acks == [] and [(c[2], c[3]) for c in replies] == [(RECOVERY_TIMEOUT_S, True)]
    assert replies[0][4] == {"message_id": "m1", "output": {"stored": "first answer"}}
    assert worker.inbox.message("m1")["settled_as"] == "expired"


@pytest.mark.parametrize("settled_as,calls", [("expired", 0), ("accepted", 2), ("duplicate", 2)])
def test_only_an_expired_message_is_left_alone_when_it_is_offered_again(tmp_path, settled_as, calls):
    """Codex on 91c864b: the new offer of an expired message got an acknowledgement and a reply with fresh time."""
    worker = Clocked(tmp_path, -1 if settled_as == "expired" else 3, [settled_as, "duplicate"])
    worker.relay._answer = None  # would fail if a tool were run
    worker.run()
    before, worker.calls = worker.inbox.message("m1"), []

    async def offer_again():
        worker.relay._receive({"message_id": "m1", "kind": "health", "deadline": when(time.time() + 5)} | call("describe", {}))
        await asyncio.gather(*worker.relay._tasks.values())
    asyncio.run(offer_again())
    assert before["settled_as"] == settled_as and len(worker.calls) == calls
    assert worker.inbox.message("m1")["reply_json"] == before["reply_json"]
    if settled_as == "expired":
        assert worker.inbox.message("m1") == before


@pytest.mark.parametrize("answers", [["silent"], ["refused", "refused", "silent"]])
def test_repeats_stay_inside_the_deadline_and_the_recovery_starts_after_it(tmp_path, answers):
    worker = Clocked(tmp_path, 0.4, [*answers, "expired"])
    _, replies = worker.run()
    on_time, late = [c for c in replies if c[1] > 0], [c for c in replies if c[1] <= 0]
    assert len(on_time) == len(answers) and len(late) == 1
    assert all(timeout <= left + 0.02 for _, left, timeout, _, _ in on_time) and late[0][2] == RECOVERY_TIMEOUT_S
    assert all(c[4] == replies[0][4] for c in replies)


@pytest.mark.parametrize("fresh", [False, True])
def test_a_relay_that_stays_silent_cannot_hold_a_call_beyond_its_time(tmp_path, fresh):
    """The real client against a relay that never answers, on the open connection and on a new one."""
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            await until(lambda: harness.relay._client is not None and relay.polls)
            relay.latency_s = 5
            started = time.monotonic()
            with pytest.raises((TimeoutError, BaseExceptionGroup)):
                await harness.relay._send("endpoint_reply", {"message_id": "x", "output": {}}, 0.12, fresh=fresh)
            return time.monotonic() - started
    assert asyncio.run(go()) < 0.5


def test_an_expired_delivery_starts_nothing_and_a_new_call_in_time_is_the_first(tmp_path):
    """D36: a request that had already expired when it arrived starts no action. Sim Hours may send it once more."""
    app = RecordingApp(delay=0.3)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            request = new_delivery(await live_product(relay, harness))
            relay.offer("m1", age_s=61, **call("deliver", request))
            first = await relay.answer("m1")
            untouched = not app.seen and harness.store.delivery(request["product_id"], request["request_id"]) is None
            relay.offer("m2", **call("deliver", request))  # the retry of Sim Hours
            return first, untouched, await relay.answer("m2")
    first, untouched, retry = asyncio.run(go())
    assert first == {"error": {"code": "invalid_call"}} and untouched
    assert retry["output"]["status"] == "handled" and len(app.seen) == 1


# --- Check contract -----------------------------------------------------------------------------------------------
def test_a_contract_check_cannot_start_a_model_a_repository_or_a_world_call(tmp_path, monkeypatch):
    """The harness as it is deployed, with every key present and an order, its repeat, a change and deliveries."""
    def forbidden(*args, **options):
        raise AssertionError("a world call")
    monkeypatch.setattr(WorldClient, "__init__", forbidden)
    monkeypatch.setattr("harness.routing.ask", forbidden)
    monkeypatch.setattr("harness.server.GitHubForge", forbidden)

    async def go():
        relay, order = FakeRelay(), new_order()
        order["world"]["mcp_url"] = "http://contract-check.invalid/mcp"  # official: not an https address
        async with relay.running(), harness_on(relay, tmp_path, settings=dict(
                pipeline=True, gemini_api_key="synthetic-g", groq_api_key="synthetic-q", builder_model="gemini:a", examiner_model="groq:b",
                github_owner="o", github_token="synthetic-t")) as harness:
            assert isinstance(harness.service.processor, Pipeline)
            answers = {}
            async def ask(name, tool, arguments):
                relay.offer(name, **call(tool, arguments))
                answers[name] = (await relay.answer(name))["output"]
            await ask("describe", "describe", {})
            await ask("order", "submit_order", order)
            await ask("repeat", "submit_order", order)
            product = answers["order"]["product_id"]
            request = new_delivery(product)
            await ask("deliver", "deliver", request)
            await ask("deliver again", "deliver", request)
            await ask("change", "submit_order", new_order() | {"kind": "change", "product_id": product})
            await ask("status", "order_status", {"order_id": order["order_id"]})
            await until(lambda: harness.store.next_work() is None)
            return answers, harness.store.all("SELECT * FROM releases"), harness.store.all("SELECT * FROM orders")
    answers, releases, orders = asyncio.run(go())
    assert answers["order"] == answers["repeat"] and answers["deliver"] == answers["deliver again"]
    assert answers["order"]["accepted"] and answers["change"]["accepted"] and answers["status"]["state"] == "queued"
    assert answers["deliver"]["status"] == "rejected"  # nothing is live, and it says so
    assert releases == [] and len(orders) == 2


def test_a_clock_that_runs_ahead_gives_no_extra_time(tmp_path):
    """The message arrived 3 s ago and has 5 s. Without a usable deadline, the time counts from its arrival."""
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            received = time.time() - 3
            def left(**item):
                return harness.relay._deadline({"message_id": "m"} | item, when(received), ("describe", {})).left()
            # sent 1 s before it arrived; sent in our future; and the cases without a usable deadline
            return [left(deadline=when(received + 4)), left(deadline=when(received + 35)), left(), left(deadline=7),
                    left(deadline="soon"), left(deadline="2026-12-15T19:51:22")]
    stated, *others = asyncio.run(go())
    assert 0 < stated <= 1.01 and all(1 < left <= 2.01 for left in others)


def test_the_confirmed_world_address_is_accepted_and_its_tokens_outlive_the_inbox(tmp_path):
    """Every real run uses this address without a run id; the tokens tell the runs apart (lead tutor, 15 December)."""
    async def go():
        relay, order = FakeRelay(), new_order()
        order["world"]["mcp_url"] = "https://simhours.10academy.org/api/mcp"
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            relay.offer("m1", **call("submit_order", order))
            await relay.answer("m1")
            await until(lambda: harness.inbox.message("m1")["settled_as"])
            clients = [WorldClient.for_order(harness.store, harness.credentials, order["order_id"], role)
                       for role in ("factory", "app")]
            return harness.inbox.message("m1")["item_json"], [(c.url, c._token) for c in clients]
    item, clients = asyncio.run(go())
    assert item is None
    assert clients == [("https://simhours.10academy.org/api/mcp", f"{role}-token-synthetic") for role in ("factory", "app")]


# --- Limits, webhooks and credentials ------------------------------------------------------------------------------------
def test_output_has_no_nul_bytes(tmp_path):
    class Odd(RecordingApp):
        async def dispatch(self, delivery):
            answer = await super().dispatch(delivery)
            return answer.model_copy(update={"summary": "a\0b"})

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=Odd()) as harness:
            relay.offer("m1", **call("deliver", new_delivery(await live_product(relay, harness))))
            return await relay.answer("m1")
    assert asyncio.run(go())["output"]["summary"] == "ab"


def test_a_webhook_reaches_the_app_once_and_gets_an_empty_reply(tmp_path):
    """The relay's own description: a webhook has `type`, `webhook_id` and `body`, and its reply is `{}`."""
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            product = await live_product(relay, harness)
            run_id = harness.store.one("SELECT run_id FROM orders")["run_id"]
            event = {"approval_id": "a1", "subject": "s", "amount": 5, "decision": "approved", "by": "x"}
            body = {"type": "approval.decided", "timestamp": "2027-01-04T10:00:00+00:00", "data": event}
            webhook = dict(kind="webhook", run_id=run_id, type="approval.decided", body=body)
            relay.offer("w1", webhook_id="wh-1", **webhook)
            first = await relay.answer("w1")
            relay.offer("w2", webhook_id="wh-1", **webhook)  # sent again under the same id
            relay.offer("w3", webhook_id="wh-2", **webhook)  # the same decision again
            relay.offer("w4", kind="webhook", run_id="unknown", webhook_id="wh-3", type="approval.decided", body=body)
            relay.offer("w5", kind="webhook", run_id=run_id)
            others = [await relay.answer(m) for m in ("w2", "w3", "w4", "w5")]
            await until(lambda: len(app.seen) == 2)
            await until(lambda: harness.inbox.message("w1")["settled_as"])
            return product, first, others, harness.inbox.message("w1")["item_json"]
    product, first, others, kept = asyncio.run(go())
    assert first == others[0] == others[1] == {"output": {}} and kept is None
    assert [o["error"]["code"] for o in others[2:]] == ["invalid_webhook", "unrecognized_webhook"]
    assert [(d.request.product_id, d.request.kind, d.request.payload["approval_id"]) for d in app.seen] == [
        (product, "approval.decided", "a1")] * 2
    assert [d.duplicate_event for d in app.seen] == [False, True]


def test_run_tokens_and_the_key_stay_out_of_records_and_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            relay.offer("m1", **call("submit_order", new_order()))
            await relay.answer("m1")
            await until(lambda: harness.inbox.message("m1")["settled_as"])
            inbox = tmp_path / "state" / "relay_inbox.sqlite3"
            return harness.inbox.message("m1")["item_json"], stat.S_IMODE(inbox.stat().st_mode)
    item, mode = asyncio.run(go())
    assert item is None  # forgotten as soon as the reply is settled
    if os.name != "nt":
        assert mode == 0o600
    shared = [p for p in tmp_path.rglob("*") if p.is_file() and "credentials" not in p.name and "relay_inbox" not in p.name]
    secrets = (KEY, "factory-token-synthetic", "app-token-synthetic")
    assert not [p for p in shared for s in secrets if s.encode() in p.read_bytes()]
    ours = "".join(r.getMessage() for r in caplog.records if r.name.startswith("harness"))
    assert ours and not [s for s in secrets if s in ours]


def test_a_wrong_key_waits_and_a_new_key_file_works_without_a_restart(tmp_path, caplog):
    file = tmp_path / "relay_key"

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, key=None, key_file=file):
            relay.offer("m1", kind="health")
            await asyncio.sleep(0.5)
            without_key = len(relay.headers)
            file.write_text("swrelay.v1.wrong-key-000000000\n")
            await asyncio.sleep(1.5)
            refused = len(relay.headers)
            file.write_text(KEY + "\n")
            return without_key, refused, await relay.answer("m1")
    without_key, refused, answer = asyncio.run(go())
    assert without_key == 0 and 1 <= refused <= 15 and "output" in answer
    assert "HTTP 401" in caplog.text and "wrong-key" not in caplog.text


def test_the_relay_address_must_be_encrypted():
    with pytest.raises(ValueError):
        Settings.from_env({"HARNESS_RELAY_URL": "http://sim.example/api/mcp/relay"})


@pytest.mark.parametrize("pasted,file", [
    (KEY, "relay_key"), (make_secret(), "registration_secret"), ("swrelay.v1.short", None), ("swrelay.v1.has space in the key", None),
    ("whsec_abc", None), ("swanpat_wrong_kind_of_token", None)])
def test_each_credential_goes_to_its_own_file(tmp_path, monkeypatch, capsys, pasted, file):
    import save_signing_secret as saver
    monkeypatch.setattr(saver, "FOLDER", tmp_path / "secrets")
    monkeypatch.setattr(saver.getpass, "getpass", lambda _: pasted + "\n")
    assert saver.main() == (0 if file else 1)
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ([file] if file else [])
    assert pasted not in capsys.readouterr().out
