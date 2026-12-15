"""The world client against a synthetic world with separate practice and live copies."""

import asyncio
import contextlib
import json

import mcp_types as types
import pytest
import uvicorn
from mcp.server.lowlevel import Server
from support import free_port, new_order, running

from harness.store import Store
from harness.timeutil import VirtualTime
from harness.world import OperationLog, RetryPolicy, WorldClient, WorldError, WorldOutcomeUnknown, WorldUnavailable

FACTORY, APP = "factory-token-aaaa", "app-token-bbbb"
FAST = RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02, call_timeout_s=3)


class SyntheticWorld:
    def __init__(self):
        self.records = {"practice": {}, "live": {}}
        self.calls, self.http_failures, self.tool_failures, self.lose_answers = [], 0, 0, 0
        self.current = None
        props = {"text": {"type": "string"}}
        tools = {
            "view": ({}, {FACTORY, APP}),
            "ask_person": ({"question": {"type": "string"}}, {FACTORY}),
            "record_add": (props | {"idempotency_key": {"type": "string"}}, {FACTORY, APP}),
        }

        async def list_tools(ctx, params):
            return types.ListToolsResult(tools=[
                types.Tool(name=n, input_schema={"type": "object", "properties": p})
                for n, (p, who) in tools.items() if self.current in who])

        async def call_tool(ctx, params):
            token, args = self.current, dict(params.arguments or {})
            copy = "practice" if token == FACTORY else "live"
            self.calls.append((params.name, args))
            if self.tool_failures:
                self.tool_failures -= 1
                return types.CallToolResult(content=[types.TextContent(type="text", text="503 from service")], is_error=True)
            if params.name == "record_add":
                self.records[copy].setdefault(args["idempotency_key"], args["text"])
            if args.get("text") == "forbidden":
                return types.CallToolResult(content=[types.TextContent(type="text", text="not allowed")], is_error=True)
            if self.lose_answers:
                self.lose_answers -= 1
                await asyncio.sleep(10)
            return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps({"copy": copy}))])

        self.inner = Server("world", on_list_tools=list_tools, on_call_tool=call_tool).streamable_http_app(
            json_response=True, stateless_http=True, host="0.0.0.0")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            token = dict(scope["headers"]).get(b"authorization", b"").decode().removeprefix("Bearer ")
            status = 401 if token not in (FACTORY, APP) else 0
            if not status and self.http_failures:
                self.http_failures -= 1
                status = 503
            if status:
                await send({"type": "http.response.start", "status": status, "headers": []})
                return await send({"type": "http.response.body", "body": b""})
            self.current = token
        await self.inner(scope, receive, send)


@contextlib.asynccontextmanager
async def world_running():
    world, port = SyntheticWorld(), free_port()
    server = uvicorn.Server(uvicorn.Config(world, port=port, log_level="warning", timeout_graceful_shutdown=1))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        yield world, f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


def in_world(work):
    async def go():
        async with world_running() as (world, url):
            return await work(world, url)
    return asyncio.run(go())


def test_each_role_sees_its_own_tools_and_its_own_copy():
    async def work(world, url):
        factory, app = WorldClient(url, FACTORY, "factory", retry=FAST), WorldClient(url, APP, "app", retry=FAST)
        await factory.call("record_add", {"text": "practice"}, idempotency_key="k")
        await app.call("record_add", {"text": "live"}, idempotency_key="k")
        with pytest.raises(WorldError, match="offers no tool"):
            await app.call("ask_person", {"question": "?"})
        return sorted(await factory.tools()), sorted(await app.tools()), world.records
    factory, app, records = in_world(work)
    assert "ask_person" in factory and "ask_person" not in app
    assert records == {"practice": {"k": "practice"}, "live": {"k": "live"}}


def test_retries_send_the_same_idempotency_key():
    async def work(world, url):
        client = WorldClient(url, APP, "app", retry=FAST)
        await client.tools()
        world.tool_failures = 2
        assert await client.call("record_add", {"text": "x"}, idempotency_key="k1") == {"copy": "live"}
        return world.calls, world.records["live"]
    calls, live = in_world(work)
    assert [args["idempotency_key"] for _, args in calls] == ["k1"] * 3 and live == {"k1": "x"}


def test_http_503_is_retried():
    async def work(world, url):
        client = WorldClient(url, APP, "app", retry=FAST)
        world.http_failures = 2
        return await client.call("view")
    assert in_world(work) == {"copy": "live"}


def test_retries_are_bounded():
    async def work(world, url):
        client = WorldClient(url, APP, "app", retry=FAST)
        await client.tools()
        world.tool_failures = 100
        with pytest.raises(WorldUnavailable):
            await client.call("record_add", {"text": "x"}, idempotency_key="k")
        return len(world.calls)
    assert in_world(work) == 3


def test_a_lost_answer_is_repeated_only_with_a_key(tmp_path):
    quick = RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02, call_timeout_s=1)

    async def work(world, url):
        store = Store(tmp_path / "s.sqlite3")
        client = WorldClient(url, FACTORY, "factory", retry=quick, operations=OperationLog(store, "p", "o"))
        await client.tools()
        world.lose_answers = 1
        await client.call("record_add", {"text": "x"}, idempotency_key="k")
        with_key, world.calls[:] = len(world.calls), []
        world.lose_answers = 1
        with pytest.raises(WorldOutcomeUnknown, match="cannot be repeated"):
            await client.call("ask_person", {"question": "?"})
        return with_key, len(world.calls), world.records["practice"]
    assert in_world(work) == (2, 1, {"k": "x"})


def test_a_change_without_a_key_never_leaves_the_harness():
    async def work(world, url):
        client = WorldClient(url, APP, "app", retry=FAST)
        with pytest.raises(WorldError, match="needs an idempotency key"):
            await client.call("record_add", {"text": "x"})
        return world.calls
    assert in_world(work) == []


def test_refusals_and_bad_tokens_are_not_retried():
    async def work(world, url):
        client = WorldClient(url, APP, "app", retry=FAST)
        with pytest.raises(WorldError, match="not allowed"):
            await client.call("record_add", {"text": "forbidden"}, idempotency_key="k")
        with pytest.raises(Exception) as caught:
            await WorldClient(url, "wrong-token", "app", retry=FAST).tools()
        assert not isinstance(caught.value, WorldUnavailable) and "wrong-token" not in str(caught.value)
        return len(world.calls)
    assert in_world(work) == 1


def test_an_unreachable_world_is_reported_as_unavailable():
    async def go():
        await WorldClient(f"http://127.0.0.1:{free_port()}/mcp", APP, "app", retry=FAST).tools()
    with pytest.raises(WorldUnavailable):
        asyncio.run(go())


def test_clients_for_an_order_hold_one_token_each(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = new_order()
            await r.sim.data("submit_order", order)
            made = [WorldClient.for_order(r.harness.store, r.harness.credentials, order["order_id"], role)
                    for role in ("factory", "app")]
            return made, order["world"]
    (factory, app), world = asyncio.run(go())
    assert (factory._token, app._token) == (world["factory_token"], world["app_token"])
    assert world["factory_token"] not in repr(factory) and world["app_token"] not in repr(vars(factory))


def test_a_missing_token_is_never_replaced_by_the_other():
    with pytest.raises(ValueError):
        WorldClient("http://x/mcp", "", "app")


def test_virtual_time_counts_calendar_days():
    start = VirtualTime.parse("2026-12-01T23:30:00Z")
    assert VirtualTime.parse("2026-12-14T00:10:00Z").whole_days_since(start) == 13
    assert VirtualTime.parse("2026-12-01T23:59:00+00:00").whole_days_since(start) == 0
