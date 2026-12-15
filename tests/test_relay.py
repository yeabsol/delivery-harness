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
from harness.relay import VERIFIED_ENVELOPES, CallEnvelope, RelayInbox, read_call, shape
from harness.server import Harness
from harness.store import Store
from harness.world import WorldClient

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
KEY = "swrelay.v1.synthetic-relay-key-0001"


def layout_a(tool, arguments):
    return {"tool": tool, "input": arguments}


def layout_b(tool, arguments):
    return {"body": {"method": "tools/call", "params": {"name": tool, "arguments": arguments}}}


SYNTHETIC = (CallEnvelope(("tool",), ("input",), "invented for tests"),
             CallEnvelope(("body", "params", "name"), ("body", "params", "arguments"), "invented for tests"))


class FakeRelay:
    """Offers a message again when it is not acknowledged, like the real one, but sooner."""

    def __init__(self, reoffer_s=0.5, latency_s=0.0):
        self.latency_s = latency_s
        self.reoffer_s, self.queue, self.acked, self.replies, self.keys = reoffer_s, {}, set(), [], []
        self.lose_replies = self.refuse_replies = self.lose_acks = self.down = 0
        self.settled, self.before_ack, self.polls, self.headers = {}, None, 0, []
        self.port = free_port()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/api/mcp/relay"

    def offer(self, message_id, kind="call", age_s=0.0, **fields):
        self.queue[message_id] = [0.0, {"message_id": message_id, "kind": kind,
                                       "sent_wall_ms": int((time.time() - age_s) * 1000)} | fields]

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
async def harness_on(relay, workdir, *, secret=None, deadline=60.0, key=KEY, key_file=None, envelopes=SYNTHETIC, **options):
    secret = secret or make_secret()
    harness = Harness(Settings(port=free_port(), workdir=Path(workdir), registration_secret=secret, deliver_deadline_s=deadline,
                               relay_url=relay.url, relay_key=key, relay_key_file=key_file), **options)
    harness.relay.base_pause_s, harness.relay.envelopes = 0.05, envelopes
    task = asyncio.create_task(harness.serve())
    try:
        await wait_http(f"http://127.0.0.1:{harness.settings.port}/healthz")
        yield harness
    finally:
        harness.server.should_exit = True
        await task


async def live_product(relay, harness):
    order = new_order()
    relay.offer(f"m-{order['order_id']}", **layout_a("submit_order", order))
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
@pytest.mark.parametrize("kind", ["health", "probe"])
def test_health_is_answered_with_describe(tmp_path, kind):
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path):
            started = time.monotonic()
            relay.offer("m1", kind=kind)
            return relay, await relay.answer("m1"), time.monotonic() - started
    relay, answer, took = asyncio.run(go())
    assert answer["output"]["contract_version"] == "1" and answer["output"]["name"] and took < 5
    assert relay.acked == {"m1"}
    assert all(h["authorization"] == f"Bearer {KEY}" and "webhook-signature" not in h for h in relay.headers)


@pytest.mark.parametrize("layout", [layout_a, layout_b])
def test_the_four_tools_work_over_the_relay(tmp_path, layout):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            order = new_order()
            relay.offer("describe", **layout("describe", {}))
            relay.offer("order", **layout("submit_order", order))
            accepted = (await relay.answer("order"))["output"]
            make_live(harness.store, order["order_id"], "1.0.0")
            relay.offer("status", **layout("order_status", {"order_id": order["order_id"]}))
            request = new_delivery(accepted["product_id"], kind="ticket.created", payload={"ticket_id": "T1", "order_id": "O1"})
            relay.offer("deliver", **layout("deliver", request))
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
            relay.offer("unknown-order", **layout_a("order_status", {"order_id": "nope"}))
            relay.offer("no-tool", surprise={"hidden": "customer words"})
            relay.offer("new-kind", kind="something")
            return [await relay.answer(m) for m in ("unknown-order", "no-tool", "new-kind")]
    codes = [a["error"]["code"] for a in asyncio.run(go())]
    assert codes == ["invalid_call", "unrecognized_call", "unknown_kind"]
    assert "surprise: {hidden: str}" in caplog.text and "customer words" not in caplog.text


# --- Reading the call ----------------------------------------------------------------------------------------
def test_no_layout_is_verified_yet_so_every_call_is_refused(tmp_path):
    """To be changed only together with a published schema or a recorded real message."""
    assert VERIFIED_ENVELOPES == ()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, envelopes=VERIFIED_ENVELOPES) as harness:
            relay.offer("a", **layout_a("submit_order", new_order()))
            relay.offer("b", **layout_b("submit_order", new_order()))
            relay.offer("h", kind="health")
            answers = [await relay.answer(m) for m in ("a", "b", "h")]
            return answers, harness.store.all("SELECT * FROM orders")
    (a, b, health), orders = asyncio.run(go())
    assert a == b == {"error": {"code": "unrecognized_call"}} and orders == []
    assert health["output"]["contract_version"] == "1"


def test_unrelated_fields_do_not_hide_a_call():
    """Codex, failure 1a on a2b0d55: a diagnostic field that names a tool made a good call unreadable."""
    delivery = new_delivery("p")
    for extra in ({"trace": {"last": "describe"}}, {"note": "describe"}, {"debug": {"tool": "submit_order", "input": new_order()}}):
        for layout in (layout_a, layout_b):
            assert read_call(extra | layout("deliver", delivery), SYNTHETIC) == ("deliver", delivery)


@pytest.mark.parametrize("content", [
    {"note": {"text": "deliver", "attached": new_delivery("p")}},  # Codex, failure 1b on a2b0d55
    {"diagnostics": {"tool": "deliver", "input": new_delivery("p")}},  # the right names in the wrong place
    {"customer": {"body": {"params": {"name": "describe", "arguments": {}}}}},
    {"token": "describe", "input": {}},
    {"tool": "refund", "input": {}}, {"tool": "Deliver", "input": new_delivery("p")}, {"tool": ["deliver"], "input": {}},
    {"tool": "deliver"}, {"tool": "deliver", "input": json.dumps(new_delivery("p"))}, {"tool": "describe", "input": None},
    {"body": "deliver"}, {"body": {"params": ["deliver", {}]}}, {},
    layout_a("describe", {}) | layout_b("describe", {}),  # two layouts at once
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
    delivery = new_delivery("p", payload={"text": "submit_order", "tool": "describe", "input": {}})
    assert read_call(layout_a("deliver", delivery), SYNTHETIC) == ("deliver", delivery)
    assert "submit_order" not in shape(layout_a("deliver", delivery))


# --- Repeats ----------------------------------------------------------------------------------------------------
def test_a_message_offered_again_runs_once_and_gets_the_same_reply(tmp_path):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            relay.offer("m1", **layout_a("deliver", new_delivery(await live_product(relay, harness))))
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
            relay.offer("m1", **layout_a("deliver", new_delivery(product)))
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
                relay.offer(f"d{i}", **layout_a("deliver", request))
                relay.offer(f"o{i}", **layout_a("submit_order", order))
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
            relay.offer("m1", **layout_a("deliver", new_delivery(product)))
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
            relay.offer("m1", **layout_a("submit_order", new_order()))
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
                relay.offer("m1", **layout_a("deliver", new_delivery(product)))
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
            # The real program, told that the invented layout is a verified one
            code = ("import runpy; from harness import relay; "
                    "relay.VERIFIED_ENVELOPES = (relay.CallEnvelope(('tool',), ('input',), 'invented for tests'),); "
                    "runpy.run_module('harness', run_name='__main__')")
            return subprocess.Popen([sys.executable, "-c", code], env=env, stderr=subprocess.PIPE, text=True)

        def kill(message_id):
            if not killed:
                killed.append(message_id)
                process.kill()
                process.wait()
        relay.before_ack = kill  # the relay takes the acknowledgement, but the harness is gone
        async with relay.running():
            process = start()
            relay.offer("m1", **layout_a("submit_order", order))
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
        inbox.keep("m1", "call", {"message_id": "m1", "kind": "call", **layout_a("deliver", new_delivery("p"))})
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
            relay.offer("m1", **layout_a("submit_order", new_order()))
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
            relay.offer("slow", **layout_a("deliver", new_delivery(await live_product(relay, harness))))
            await until(lambda: app.seen)
            relay.offer("m1", kind="health")
            await relay.answer("m1", seconds=2)
            return "slow" in relay.settled
    assert asyncio.run(go()) is False


@pytest.mark.parametrize("age,longest", [(0, 5), (2.5, 2.5), (4.5, 0.5), (60, 1)])  # 5 s after sending; or at once
def test_the_deadline_counts_from_the_sending_time(tmp_path, age, longest):
    """With a 5 s limit the harness answers within 4 s of sending. A late message never gets the full time again."""
    app = RecordingApp(delay=2 if age > 4 else 10)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app, deadline=5.0) as harness:
            product, request = await live_product(relay, harness), new_delivery("later")
            request["product_id"] = product
            started = time.monotonic()
            relay.offer("m1", age_s=age, **layout_a("deliver", request))
            first, took = await relay.answer("m1"), time.monotonic() - started
            if age > 4:  # the work goes on, and a retry gets the first answer
                await until(lambda: harness.store.delivery(product, request["request_id"])["state"] == "done")
            relay.offer("m2", **layout_a("deliver", request))
            return first, took, await relay.answer("m2"), harness.store.delivery(product, request["request_id"])
    first, took, retry, row = asyncio.run(go())
    assert first["output"]["status"] == "deferred" and first["output"]["served_by_version"] == "1.0.0"
    assert took < longest and (took > 3 or age)
    assert retry == first and len(app.seen) == 1
    if age > 4:
        assert json.loads(row["outcome_json"])["status"] == "handled"


@pytest.mark.parametrize("kind,age,limit", [("call", 59.15, 60), ("health", 4.6, 5), ("probe", 4.6, 5)])
def test_a_reply_at_the_last_moment_is_still_in_time(tmp_path, kind, age, limit):
    """Codex, failure 2 on a2b0d55: replies after 61.22 s of 60 and 5.49 s of 5. Every call to the relay takes 0.25 s."""
    app = RecordingApp(delay=2)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            product = await live_product(relay, harness)
            relay.latency_s = 0.25
            sent = time.time() - age
            relay.offer("m1", kind=kind, age_s=age, **(layout_a("deliver", new_delivery(product)) if kind == "call" else {}))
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


def test_a_clock_that_runs_ahead_gives_no_extra_time(tmp_path):
    """A sending time in our future is replaced by the time of receipt, so the deadline starts running at once."""
    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            received = time.time() - 3
            text = datetime.fromtimestamp(received, timezone.utc).isoformat()
            ahead = harness.relay._deadline({"sent_wall_ms": (received + 30) * 1000}, text, ("describe", {}))
            behind = harness.relay._deadline({"sent_wall_ms": (received - 1) * 1000}, text, ("describe", {}))
            return ahead.left(), behind.left()
    ahead, behind = asyncio.run(go())
    assert 1 < ahead <= 2.01 and 0 < behind <= 1.01


def test_the_confirmed_world_address_is_accepted_and_its_tokens_outlive_the_inbox(tmp_path):
    """Every real run uses this address without a run id; the tokens tell the runs apart (lead tutor, 15 December)."""
    async def go():
        relay, order = FakeRelay(), new_order()
        order["world"]["mcp_url"] = "https://simhours.10academy.org/api/mcp"
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            relay.offer("m1", **layout_a("submit_order", order))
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
            relay.offer("m1", **layout_a("deliver", new_delivery(await live_product(relay, harness))))
            return await relay.answer("m1")
    assert asyncio.run(go())["output"]["summary"] == "ab"


def test_a_webhook_is_kept_and_not_called_handled(tmp_path):
    app = RecordingApp()

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path, dispatcher=app) as harness:
            relay.offer("w1", kind="webhook", anything={"type": "approval.decided", "data": {"approval_id": "a1"}})
            answer = await relay.answer("w1")
            await until(lambda: harness.inbox.message("w1")["settled_as"])
            return answer, json.loads(harness.inbox.message("w1")["item_json"])
    answer, kept = asyncio.run(go())
    assert answer == {"error": {"code": "webhook_not_supported"}} and app.seen == []
    assert kept["anything"]["data"]["approval_id"] == "a1"


def test_run_tokens_and_the_key_stay_out_of_records_and_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)

    async def go():
        relay = FakeRelay()
        async with relay.running(), harness_on(relay, tmp_path) as harness:
            relay.offer("m1", **layout_b("submit_order", new_order()))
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
