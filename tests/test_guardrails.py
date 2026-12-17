"""The operator's kill switch and the cost of model calls (requirement R9)."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import httpx2
import pytest
from support import RecordingApp, make_live, new_delivery, new_order, running
from test_pipeline import ASK, PAY, Provider, Services, router_on, store_in

from harness import control
from harness.apps import RunHeld
from harness.config import Settings
from harness.gateway import Gateway, Instance, NotNow
from harness.mold import Guard
from harness.models import ask, is_free, resolve
from harness.pipeline import Pipeline
from harness.routing import For, NoModel, Router, RunStopped
from harness.store import EVERYTHING, Store

PAID = "openrouter:some/paid-model"


def known_run(tmp_path, monkeypatch, run="run-1"):
    store = Store(tmp_path / "state" / "harness.sqlite3")
    real = Store.all
    monkeypatch.setattr(Store, "all", lambda self, sql, *a: [{"run_id": run}] if sql.startswith("SELECT run_id FROM orders UNION") else real(self, sql, *a))
    return store


# --- the operator's command ---------------------------------------------------------------------------------------------------
def test_the_operator_stops_and_resumes_one_run(tmp_path, monkeypatch, capsys):
    store = known_run(tmp_path, monkeypatch)
    assert control.main(["stop", "run-1", "wrong", "refunds"], tmp_path) == 0
    assert store.stopped("run-1") == "wrong refunds" and store.stopped("run-2") is None  # seen by the running harness at once
    assert json.loads(capsys.readouterr().out)["stopped"][0]["run_id"] == "run-1"
    assert control.main(["resume", "run-1"], tmp_path) == 0 and store.stopped("run-1") is None


def test_stopping_everything_also_holds_for_runs_that_come_later(tmp_path, monkeypatch):
    store = known_run(tmp_path, monkeypatch)
    assert control.main(["stop", "all", "emergency"], tmp_path) == 0
    assert store.stopped("run-1") == store.stopped("a later run") == store.stopped(None) == "emergency"
    control.main(["resume", "run-1"], tmp_path)
    assert store.stopped("run-1") == "emergency"  # one run cannot leave a stop of everything
    assert control.main(["resume", "all"], tmp_path) == 0 and store.stopped("run-1") is None


def test_a_mistyped_command_is_never_taken_for_a_stop(tmp_path, monkeypatch, capsys):
    assert control.main(["stop", "all", "x"], tmp_path) == 1 and not (tmp_path / "state").exists()
    store = known_run(tmp_path, monkeypatch)
    assert control.main(["stop", "run-9", "x"], tmp_path) == 1 and "known runs: ['run-1']" in capsys.readouterr().err
    for wrong in ([], ["halt", "all", "x"], ["stop", "all"], ["stop"], ["resume"]):
        assert control.main(wrong, tmp_path) == 2
    assert store.all("SELECT * FROM stopped_runs") == []


def test_the_real_query_for_known_runs_works(tmp_path, capsys):
    Store(tmp_path / "state" / "harness.sqlite3")
    assert control.main(["status"], tmp_path) == 0
    assert json.loads(capsys.readouterr().out) == {"stopped": [], "known_runs": [], "actions_sent_without_a_confirmed_result": []}


# --- what a stop holds back ----------------------------------------------------------------------------------------------------
def test_a_stop_while_the_approval_is_checked_still_holds_the_payment(tmp_path):
    """Checking an approval can ask other services. A stop that arrives meanwhile counts."""
    store, services = store_in(tmp_path), Services()
    instance, gateway = Instance("p", "1", services, [Guard(PAY, "amount", 12000, ASK, "amount")], store, "run"), Gateway(None)
    checked = gateway._approved

    async def slow(*args):
        await checked(*args)
        store.stop_run(EVERYTHING, "stop now")
    gateway._approved = slow
    body = {"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": 5}}
    with pytest.raises(NotNow, match="stop now"):
        asyncio.run(gateway.perform(instance, "act", body, "rq"))
    assert services.done == [] and store.all("SELECT * FROM business_actions") == []
    store.resume_run(EVERYTHING)
    gateway._approved = checked
    asyncio.run(gateway.perform(instance, "act", body, "rq"))
    assert len(services.done) == 1


def test_an_event_during_a_stop_is_kept_and_finished_after_it(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.service.MAX_ATTEMPTS", 1)

    class App(RecordingApp):
        held = True

        async def dispatch(self, delivery):
            if self.held:
                raise RunHeld("the run is stopped")
            return await super().dispatch(delivery)

    async def go():
        async with running(tmp_path, dispatcher=(app := App())) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            request = new_delivery(product)
            assert (await r.sim.data("deliver", request))["status"] == "deferred"
            first = r.harness.store.delivery(product, request["request_id"])["state"]
            app.held = False
            r.harness.store.postpone_delivery(product, request["request_id"], 0)  # the next regular try, without its delay
            for _ in range(100):
                if (state := r.harness.store.delivery(product, request["request_id"])["state"]) == "done":
                    break
                await asyncio.sleep(0.1)
            return first, state
    assert asyncio.run(go()) == ("processing", "done")


def test_a_stopped_build_waits_and_does_not_fail(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.service.MAX_ATTEMPTS", 1)
    monkeypatch.setattr(RunStopped, "retry_after_s", 0.1)

    class Build:
        tries = 0

        async def process(self, order_id):
            self.tries += 1
            if self.tries < 4:
                raise RunStopped("stopped")

    async def go():
        async with running(tmp_path, processor=(build := Build())) as r:
            order = new_order()
            await r.sim.data("submit_order", order)
            for _ in range(100):
                if build.tries == 4:
                    break
                await asyncio.sleep(0.1)
            found = r.harness.store.order(order["order_id"])
            return build.tries, found["state"], found["note"][:6]
    assert asyncio.run(go()) == (4, "queued", "Paused")


@pytest.mark.parametrize("stopped", [True, False])
def test_a_stop_holds_back_a_version_that_passed_the_gate(tmp_path, stopped):
    store, told = store_in(tmp_path), []

    class Reports:
        async def call(self, tool, arguments):
            told.append(tool)

    class Host:
        def folder(self, *_):
            return tmp_path  # exists, so nothing is copied

        async def healthy(self, _):
            return True

    class Forge:
        def verify_commit(self, *_):
            return True
    order = {"order_id": "o", "product_id": "p", "run_id": "run"}
    release = {"state": "healthy"}
    activated = []
    pipeline = object.__new__(Pipeline)
    pipeline.store, pipeline.host, pipeline.forge, pipeline.router = store, Host(), Forge(), None
    pipeline._state = lambda *_: None
    store.one = lambda sql, *a: {"x": 1} if "FROM releases" in sql else Store.one(store, sql, *a)
    store.release_for_order, store.activate_release = lambda _: release, lambda *a: activated.append(a)
    if stopped:
        store.stop_run("run", "wait")
    work = pipeline._release(order, None, {"version": "1.0.0", "purpose": "x"}, "c", SimpleNamespace(web_url="u"), tmp_path, Reports())
    if stopped:
        with pytest.raises(RunStopped):
            asyncio.run(work)
    else:
        asyncio.run(work)
    assert bool(activated) is bool(told) is not stopped


def test_the_command_reaches_a_harness_in_another_process(tmp_path):
    store = Store(tmp_path / "state" / "harness.sqlite3")
    done = subprocess.run([sys.executable, "-m", "harness.control", "stop", "all", "from another process"], capture_output=True, text=True,
                          env=os.environ | {"SIMHOURS_WORKDIR": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    assert store.stopped("any") == "from another process"


@pytest.mark.parametrize("held_tries", [3, 8])
def test_a_long_stop_takes_no_tries_away(tmp_path, monkeypatch, held_tries):
    """After the stop, the build and the event still have their five tries, so one small error does not end them."""
    monkeypatch.setattr(RunStopped, "retry_after_s", 0.02)
    monkeypatch.setattr("harness.service.min", lambda *_: 0.02, raising=False)  # hardly any delay between the tries

    class Both(RecordingApp):
        builds = events = 0

        async def process(self, order_id):
            self.builds += 1
            if self.builds <= held_tries:
                raise RunStopped("stopped")
            if self.builds <= held_tries + 4:
                raise RuntimeError("a small error")

        async def dispatch(self, delivery):
            self.events += 1
            if self.events <= held_tries:
                raise RunHeld("stopped")
            if self.events <= held_tries + 4:
                raise RuntimeError("a small error")
            return await super().dispatch(delivery)

    async def go():
        async with running(tmp_path, processor=(both := Both()), dispatcher=both) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            store = r.harness.store
            for _ in range(200):
                if (work := store.one("SELECT state FROM pending_work WHERE kind='order'"))["state"] in ("done", "failed"):
                    break
                await asyncio.sleep(0.1)
            make_live(store, order["order_id"])
            request = new_delivery(product)
            await r.sim.data("deliver", request)
            for _ in range(300):
                if (state := store.delivery(product, request["request_id"])["state"]) != "processing":
                    break
                store.postpone_delivery(product, request["request_id"], 0)
                await asyncio.sleep(0.1)
            return work["state"], both.builds, state, both.events
    assert asyncio.run(go()) == ("done", held_tries + 5, "done", held_tries + 5)


# --- cost -----------------------------------------------------------------------------------------------------------------------
class Priced(Provider):
    def __init__(self, cost, status=200):
        super().__init__()
        self.cost, self.status = cost, status

    async def handle_async_request(self, request):
        self.asked.append(json.loads(await request.aread())["model"])
        return httpx2.Response(self.status, json={"usage": {"prompt_tokens": 7, "completion_tokens": 3} | ({} if self.cost is None else {"cost": self.cost}),
                                                  "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})


def paid_router(tmp_path, provider, budget):
    return Router(Settings(openrouter_api_key="k", budget_usd=budget), store_in(tmp_path), transport=provider, routes={"plan": (PAID,)})


def test_which_models_are_free():
    assert is_free("gemini:x") and is_free("groq:x") and is_free("openrouter:a/b:free")
    assert not is_free(PAID) and not is_free("simhours:x:free") and not is_free("unknown:x")


@pytest.mark.parametrize("budget", [None, 0.0, 5.0])
def test_no_paid_model_is_ever_asked_also_not_with_a_budget(tmp_path, budget):
    provider = Priced(0.01)
    router = paid_router(tmp_path, provider, budget)

    async def go():
        return await asyncio.gather(*(router.complete("plan", "x", call=For("run")) for _ in range(5)), return_exceptions=True)
    assert all(isinstance(e, NoModel) for e in asyncio.run(go()))
    assert provider.asked == [] and router.candidates("plan") == []


def test_a_paid_builder_in_the_settings_is_passed_over(tmp_path):
    router = router_on(store_in(tmp_path))
    paid = Router(replace(router.settings, builder_model=PAID, openrouter_api_key="k", budget_usd=9.0), router.store)
    assert PAID not in paid.models() and all(map(is_free, paid.models())) and paid.candidates("implement")


def test_an_unknown_price_in_our_records_is_not_zero(tmp_path):
    """No paid model is used now. Should one ever be, nobody may take its missing price for zero."""
    router = router_on(store_in(tmp_path), Provider())
    router.store.add_model_call(at=1.0, run_id="run", product_id="p", entry_id="e-1", request_id=None, stage="plan", model=PAID, input_tokens=1,
                                output_tokens=1, cost_usd=None, latency_ms=1, outcome="ok", note="")
    assert router.store.stage_usage("e-1")["cost_usd"] is None
    with pytest.raises(RunStopped, match="without a known price"):
        asyncio.run(router.complete("plan", "x", call=For("run")))


@pytest.mark.parametrize("told,kept", [(0.04, 0.04), (None, None), ("free", None), (-1, None), (True, None)])
def test_only_a_stated_price_is_a_price(told, kept):
    answer = asyncio.run(ask(resolve(Settings(openrouter_api_key="k"), PAID)[0], "some/paid-model", "x", transport=Priced(told)))
    assert answer.cost_usd == kept


def test_free_calls_cost_nothing(tmp_path):
    store = store_in(tmp_path)
    asyncio.run(router_on(store, Provider()).complete("plan", "x", call=For("run", "p", "e-1")))
    assert store.stage_usage("e-1")["cost_usd"] == 0
