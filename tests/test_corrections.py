"""Regression tests for the corrections approved after the first M1 review.

Each was run against commit 71d307d first; evidence/m1-corrections/ holds both results.
"""

import asyncio
import contextlib
import json
import os
import stat

import mcp_types as types
import pytest
import uvicorn
from mcp.server.lowlevel import Server
from support import (
    RecordingApp, free_port, make_live, new_delivery, new_order, running, signed_headers,
)

from harness.store import CredentialStore, Store
from harness.world import OperationLog, RetryPolicy, WorldClient, WorldError, WorldOutcomeUnknown

unix_only = pytest.mark.skipif(os.name == "nt", reason="uses Unix file modes")


# --- 1. The version that handled a request -----------------------------------------------------
async def product_with_v1(r, **order_fields):
    order = new_order(**order_fields)
    product = (await r.sim.data("submit_order", order))["product_id"]
    make_live(r.harness.store, order["order_id"], "1")
    return product


async def switch_to_v2(r, product, **order_fields):
    change = new_order(kind="change", product_id=product, **order_fields)
    assert (await r.sim.data("submit_order", change))["accepted"]
    make_live(r.harness.store, change["order_id"], "2")


async def finished(r, product, request, seconds=8):
    for _ in range(int(seconds * 20)):
        row = r.harness.store.delivery(product, request["request_id"])
        if row["state"] == "done":
            return row
        await asyncio.sleep(0.05)
    raise TimeoutError("the delivery did not finish")


def test_a_switch_during_a_request_does_not_change_who_served_it(tmp_path):
    app = RecordingApp(delay=3)

    async def go():
        async with running(tmp_path, dispatcher=app, deadline=2.0) as r:
            product = await product_with_v1(r)
            request = new_delivery(product)
            waiting = asyncio.create_task(r.sim.data("deliver", request))
            while not app.seen:
                await asyncio.sleep(0.02)
            await switch_to_v2(r, product)
            first = await waiting
            row = await finished(r, product, request)
            return first, await r.sim.data("deliver", request), row
    first, repeated, row = asyncio.run(go())
    assert app.seen[0].release["version"] == "1" and len(app.seen) == 1
    assert first["status"] == "deferred" and first["served_by_version"] == "1"
    assert repeated == first and row["served_by_version"] == "1"
    assert json.loads(row["outcome_json"])["served_by_version"] == "1"


def test_a_retry_on_the_new_version_is_recorded_without_rewriting_the_answer(tmp_path):
    app = RecordingApp(failures=1)

    async def go():
        async with running(tmp_path, dispatcher=app, deadline=2.0) as r:
            product = await product_with_v1(r)
            request = new_delivery(product)
            first = await r.sim.data("deliver", request)
            await switch_to_v2(r, product)
            row = await finished(r, product, request)
            return first, await r.sim.data("deliver", request), row
    first, repeated, row = asyncio.run(go())
    assert [d.release["version"] for d in app.seen] == ["1", "2"]
    assert first["served_by_version"] == "1" and repeated == first and row["served_by_version"] == "1"
    assert json.loads(row["outcome_json"])["served_by_version"] == "2"


# --- 2. Tokens belong to the accepted order ------------------------------------------------------
def with_tokens(order, name):
    return order | {"world": order["world"] | {"factory_token": f"{name}-factory-token", "app_token": f"{name}-app-token"}}


def tokens(r, order_id):
    return [r.harness.credentials.get(order_id, f"world.{role}_token") for role in ("factory", "app")]


def test_a_rejected_order_leaves_no_tokens_behind(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            refused = with_tokens(new_order(kind="change", product_id="prd-unknown"), "rejected")
            assert (await r.sim.data("submit_order", refused))["accepted"] is False
            left = r.harness.credentials.all("SELECT * FROM credentials")
            accepted = with_tokens(new_order(), "accepted") | {"order_id": refused["order_id"]}
            assert (await r.sim.data("submit_order", accepted))["accepted"] is True
            # A repeat with other tokens must not replace those of the accepted order either.
            await r.sim.data("submit_order", with_tokens(accepted, "later"))
            return left, tokens(r, refused["order_id"])
    left, kept = asyncio.run(go())
    assert kept == ["accepted-factory-token", "accepted-app-token"]
    assert left == []


def test_tokens_stay_consistent_when_storing_the_order_fails_or_the_process_dies(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order = with_tokens(new_order(), "first")
            real = r.harness.store.create_order

            def broken(**_):
                raise OSError("synthetic disk failure")
            r.harness.store.create_order = broken
            with contextlib.suppress(Exception):
                await r.sim.call("submit_order", order)
            after_failure = r.harness.credentials.all("SELECT * FROM credentials")
            r.harness.store.create_order = real
            # What a crash between the two databases leaves: tokens with no order.
            r.harness.credentials.save(order["order_id"], {"world.app_token": "orphan-app-token"})
            secret = r.secret
        async with running(tmp_path, secret) as r:
            after_restart = r.harness.credentials.all("SELECT * FROM credentials")
            r.harness.credentials.save(order["order_id"], {"world.app_token": "orphan-app-token"})
            await r.sim.data("submit_order", with_tokens(order, "second"))
            accepted = tokens(r, order["order_id"])
        async with running(tmp_path, secret) as r:
            return after_failure, after_restart, accepted, tokens(r, order["order_id"])
    after_failure, after_restart, accepted, kept = asyncio.run(go())
    assert accepted == kept == ["second-factory-token", "second-app-token"]
    assert after_failure == [] and after_restart == []


# --- 3. State files are private, also when they already exist ----------------------------------------
def modes(folder):
    return {p.name: stat.S_IMODE(p.stat().st_mode) for p in [folder, *folder.iterdir()]}


@unix_only
def test_existing_state_is_made_private_before_it_is_opened(tmp_path):
    folder = tmp_path / "state"
    first = CredentialStore(folder / "c.sqlite3")
    first.save("o", {"world.app_token": "synthetic-token"})
    # Side files stay behind when a process is killed, so loosen them while the database is open.
    for path in folder.iterdir():
        path.chmod(0o644)
    folder.chmod(0o755)
    again = CredentialStore(folder / "c.sqlite3")
    assert again.get("o", "world.app_token") == "synthetic-token"
    found = modes(folder)
    assert {"c.sqlite3", "c.sqlite3-wal", "c.sqlite3-shm"} <= set(found)
    assert all(mode & 0o077 == 0 for mode in found.values()), found


@unix_only
@pytest.mark.parametrize("name", ["c.sqlite3", "c.sqlite3-wal"])
def test_state_that_is_a_link_is_refused(tmp_path, name):
    folder, elsewhere = tmp_path / "state", tmp_path / "elsewhere"
    folder.mkdir()
    elsewhere.write_bytes(b"")
    (folder / name).symlink_to(elsewhere)
    with pytest.raises(Exception, match="not a private file"):
        CredentialStore(folder / "c.sqlite3")
    assert elsewhere.read_bytes() == b""


@unix_only
def test_a_restarted_harness_repairs_loose_state(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            order, secret = new_order(), r.secret
            await r.sim.data("submit_order", order)
        for path in [tmp_path / "state", *(tmp_path / "state").iterdir()]:
            path.chmod(0o777)
        async with running(tmp_path, secret) as r:
            return modes(tmp_path / "state"), tokens(r, order["order_id"]), order
    found, kept, order = asyncio.run(go())
    assert all(mode & 0o077 == 0 for mode in found.values()), found
    assert kept == [order["world"]["factory_token"], order["world"]["app_token"]]


# --- 4. An error does not prove that nothing happened --------------------------------------------------
class ActsThenFails:
    """A service that does the work and then reports an outage."""

    def __init__(self, how):
        self.how, self.failures, self.done, self.keys, self.reads = how, 1, [], [], 0
        props = {"text": {"type": "string"}}
        tools = {"refund_make": props | {"idempotency_key": {"type": "string"}}, "ask_person": props, "case_read": {}}

        async def list_tools(ctx, params):
            return types.ListToolsResult(tools=[
                types.Tool(name=n, input_schema={"type": "object", "properties": p}) for n, p in tools.items()])

        async def call_tool(ctx, params):
            args = params.arguments or {}
            key = args.get("idempotency_key")
            if params.name == "case_read":
                self.reads += 1
            elif key is None or key not in self.keys:
                self.done.append(params.name)
            self.keys.append(key)
            if self.failures:
                self.failures -= 1
                if self.how == "http":
                    self.fail_http = True
                return types.CallToolResult(is_error=True, content=[
                    types.TextContent(type="text", text="503 service unavailable")])
            return types.CallToolResult(content=[types.TextContent(type="text", text='{"ok": true}')])

        self.fail_http = False
        self.inner = Server("world", on_list_tools=list_tools, on_call_tool=call_tool).streamable_http_app(
            json_response=True, stateless_http=True, host="0.0.0.0")

    async def __call__(self, scope, receive, send):
        held = []

        async def hold(message):
            held.append(message)
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        await self.inner(scope, receive, hold)
        if self.fail_http:
            self.fail_http = False
            held = [{"type": "http.response.start", "status": 503, "headers": []},
                    {"type": "http.response.body", "body": b""}]
        for message in held:
            await send(message)


def with_service(how, work, **options):
    async def go():
        service, port = ActsThenFails(how), free_port()
        server = uvicorn.Server(uvicorn.Config(service, port=port, log_level="warning", timeout_graceful_shutdown=1))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.02)
        try:
            client = WorldClient(f"http://127.0.0.1:{port}/mcp", "synthetic-app-token", "app",
                                 retry=RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02, call_timeout_s=3), **options)
            await client.tools()
            return await work(service, client)
        finally:
            server.should_exit = True
            await task
    return asyncio.run(go())


@pytest.mark.parametrize("how", ["tool error", "http"])
def test_an_unkeyed_action_that_reports_an_outage_is_not_repeated(tmp_path, how):
    async def work(service, client):
        for _ in range(2):  # not by the client, and not when the caller tries again
            with pytest.raises(WorldOutcomeUnknown):
                await client.call("ask_person", {"text": "?"})
        return service.done
    assert with_service(how, work, operations=OperationLog(Store(tmp_path / "s.sqlite3"), "p", "o")) == ["ask_person"]


@pytest.mark.parametrize("how", ["tool error", "http"])
def test_a_keyed_action_that_reports_an_outage_is_repeated_with_its_key(how):
    async def work(service, client):
        await client.call("refund_make", {"text": "x"}, idempotency_key="ticket-1:refund")
        return service.done, service.keys
    assert with_service(how, work) == (["refund_make"], ["ticket-1:refund"] * 2)


def test_only_a_known_read_is_repeated_without_a_key():
    async def work(service, client):
        assert await client.call("case_read") == {"ok": True}
        with pytest.raises(WorldError, match="needs an idempotency key"):
            await client.call("refund_make", {"text": "x"})
        return service.reads, service.done
    assert with_service("tool error", work, reads={"case_read"}) == (2, [])


# --- 5. Origin, as the MCP transport specification requires ----------------------------------------------
PING = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "describe", "arguments": {}}}).encode()


def test_a_supplied_origin_must_be_allowed_and_a_missing_one_is_fine(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            async def post(origin, headers=None):
                headers = signed_headers(r.secret, PING) if headers is None else headers
                return (await r.raw(PING, headers | ({"origin": origin} if origin is not None else {}))).status_code
            kept = signed_headers(r.secret, PING)
            return {
                "none": await post(None),
                "foreign": [await post(o) for o in ("https://evil.example", "null", "", "http://127.0.0.1")],
                "foreign and unsigned": await post("https://evil.example", {}),
                "unsigned": await post(None, {}),
                "refused id can still be used": [await post("https://evil.example", kept), await post(None, kept)],
            }
    assert asyncio.run(go()) == {
        "none": 200, "foreign": [403] * 4, "foreign and unsigned": 403, "unsigned": 401,
        "refused id can still be used": [403, 200]}


def test_allowed_origins_are_a_setting(tmp_path):
    from harness.config import Settings
    allowed = Settings.from_env({"HARNESS_ALLOWED_ORIGINS": "https://one.example, HTTPS://Two.example:8443/"}).allowed_origins
    assert allowed == {"https://one.example", "https://two.example:8443"}
    assert Settings.from_env({}).allowed_origins == frozenset()
    for bad in ("*", "one.example", "https://one.example/path", "null"):
        with pytest.raises(ValueError):
            Settings.from_env({"HARNESS_ALLOWED_ORIGINS": bad})

    async def go():
        async with running(tmp_path, allowed_origins=allowed) as r:
            answers = []
            for origin in ("https://one.example", "https://two.example:8443", "https://two.example", "http://one.example"):
                headers = signed_headers(r.secret, PING) | {"origin": origin}
                answers.append((await r.raw(PING, headers)).status_code)
            return answers
    assert asyncio.run(go()) == [200, 200, 403, 403]


# --- 7. Evidence is exported by the harness itself, run by run ---------------------------------------------
def exported(workdir, kind):
    return {str(p.relative_to(workdir / "evidence" / kind)): [json.loads(x) for x in p.read_text().splitlines()]
            for p in sorted((workdir / "evidence" / kind).rglob("*.jsonl"))}


def test_records_are_exported_automatically_and_kept_apart_by_run(tmp_path):
    from harness.evidence import reconcile
    app = RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=app) as r:
            store = r.harness.store
            one = await product_with_v1(r, run_id="run-one")
            two = await product_with_v1(r, run_id="Run/../One")  # ids are text from outside, not file names
            for product in (one, two):
                await r.sim.data("deliver", new_delivery(product, "req-1"))
            # The same product, continued in a third run.
            await switch_to_v2(r, one, run_id="run-three")
            await r.sim.data("deliver", new_delivery(one, "req-2"))
            await r.sim.data("deliver", new_delivery("never-ordered", "req-3"))
            entry = store.start_stage(product_id=one, order_id="o", run_id="run-three", stage="local-test",
                                      harness="pytest", model="none")
            store.finish_stage(entry, outcome="ok", duration_ms=1)
            for _ in range(100):  # nobody asks for the export
                if len(list((tmp_path / "evidence").rglob("*.jsonl"))) == 5:
                    break
                await asyncio.sleep(0.1)
            while_running = exported(tmp_path, "deliveries")
            await r.sim.data("deliver", new_delivery(one, "req-4"))
        # Stopped: the last record is there too, and the files match the database.
        store = Store(tmp_path / "state" / "harness.sqlite3")
        return one, two, while_running, reconcile(store, tmp_path / "evidence")
    one, two, while_running, report = asyncio.run(go())
    assert len(while_running) == 4 and report["result"] == "PASS", report
    rows = [row for rows in exported(tmp_path, "deliveries").values() for row in rows]
    assert sorted((str(r["run_id"]), r["product_id"], r["request_id"], r["served_by_version"]) for r in rows) == sorted([
        ("run-one", one, "req-1", "1"), ("Run/../One", two, "req-1", "1"), ("run-three", one, "req-2", "2"),
        ("None", "never-ordered", "req-3", None), ("run-three", one, "req-4", "2")])
    assert [len({r["run_id"] for r in rows}) for rows in exported(tmp_path, "deliveries").values()] == [1] * 4
    assert [r["run_id"] for rows in exported(tmp_path, "ledger").values() for r in rows] == ["run-three"]


def test_reconciliation_notices_changed_missing_and_extra_records(tmp_path):
    from harness.evidence import export, reconcile
    store = Store(tmp_path / "s.sqlite3")
    for n in range(2):
        store.claim_delivery(product_id="p", request_id=f"q{n}", kind="k", virtual_now="v", request={}, retry_after_s=9)
    export(store, tmp_path / "out")
    assert reconcile(store, tmp_path / "out")["result"] == "PASS"
    file = next((tmp_path / "out").rglob("*.jsonl"))
    good = file.read_text()
    for bad in (good.replace("q1", "q9"), good.splitlines(True)[0], good + good.splitlines(True)[0]):
        file.write_text(bad)
        assert reconcile(store, tmp_path / "out")["result"] == "FAIL"
    file.write_text(good)
    (file.parent / "extra.jsonl").write_text("{}\n")
    assert reconcile(store, tmp_path / "out")["result"] == "FAIL"


def test_a_database_from_the_first_version_gains_run_attribution(tmp_path):
    path = tmp_path / "s.sqlite3"
    store = Store(path)
    product = store.create_order(order_id="o", run_id="old-run", kind="new_product", product_id=None, client_name="c",
                                 request_text="t", public={}, virtual_now="v", input_hash="h")[0]["product_id"]
    store.claim_delivery(product_id=product, request_id="q", kind="k", virtual_now="v", request={}, retry_after_s=9)
    if "run_id" in {c["name"] for c in store.all("SELECT name FROM pragma_table_info('deliveries')")}:
        with store.tx() as db:  # back to the first layout
            db.execute("ALTER TABLE deliveries DROP COLUMN run_id")
            db.execute("ALTER TABLE webhook_ids DROP COLUMN request_hash")
            db.execute("ALTER TABLE webhook_ids DROP COLUMN result_json")
            db.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    store.close()
    assert Store(path).delivery(product, "q")["run_id"] == "old-run"
