"""Run 2 may use one paid pair, with a hard cap on everything that it spends. Free models take over, and no run stops for it."""

import asyncio
import json
import sys
from pathlib import Path

import httpx2
import pytest

from harness.config import Settings
from harness.routing import For, NoModel, Router
from test_pipeline import Clock, store_in

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from key_budget import highest_cap  # noqa: E402

BUILDER, EXAMINER = "openrouter:anthropic/claude-sonnet-5.5", "openrouter:openai/gpt-5.6-luna"


class Provider(httpx2.AsyncBaseTransport):
    """Paid models answer at `cost`, which None leaves out, or with `status`; free ones always answer."""

    def __init__(self, cost=0.1, status=200, breaks=False):
        self.cost, self.status, self.breaks, self.bodies = cost, status, breaks, []

    async def handle_async_request(self, request):
        body = json.loads(await request.aread())
        self.bodies.append(body)
        paid = body["model"] in (BUILDER.partition(":")[2], EXAMINER.partition(":")[2])
        await asyncio.sleep(0.01)
        if paid and self.breaks:
            raise httpx2.ReadTimeout("too slow")
        usage = {"prompt_tokens": 7, "completion_tokens": 3} | ({"cost": self.cost} if paid and self.cost is not None else {})
        return httpx2.Response(self.status if paid else 200, json={"usage": usage, "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})


def route(tmp_path, provider, cap=2.0, **more):
    clock = Clock()
    settings = Settings(**({"openrouter_api_key": "k", "gemini_api_key": "g", "groq_api_key": "q", "builder_model": BUILDER, "examiner_model": EXAMINER,
                            "paid_cap_usd": cap} | more))
    return Router(settings, store_in(tmp_path), transport=provider, clock=clock, sleep=clock.sleep)


def spent(router):
    return router.store.one("SELECT COALESCE(SUM(cost_usd),0) AS usd FROM model_calls")["usd"]


def paid(provider):
    return [b for b in provider.bodies if b["model"] == BUILDER.partition(":")[2]]


def test_the_named_pair_comes_first_and_free_models_stay_behind_it(tmp_path):
    router = route(tmp_path, Provider())
    for stage, first in (("implement", BUILDER), ("fix", BUILDER), ("examine", EXAMINER), ("review_check", EXAMINER)):
        found = router.candidates(stage)
        assert found[0] == first and len(found) > 1 and not {BUILDER, EXAMINER} & set(found[1:])
    for stage, last in (("interview", EXAMINER), ("mold", BUILDER), ("plan", BUILDER)):
        found = router.candidates(stage)
        assert found[-1] == last and len(found) > 1 and not {BUILDER, EXAMINER} & set(found[:-1])
    assert not {BUILDER, EXAMINER} & set(router.candidates("read"))


@pytest.mark.parametrize("cap", [None, 0.0])
def test_without_a_cap_nothing_paid_is_asked(tmp_path, cap):
    assert not {BUILDER, EXAMINER} & set(route(tmp_path, Provider(), cap).models())


def test_a_paid_model_without_a_known_price_is_never_asked(tmp_path):
    assert "openrouter:some/dear-model" not in route(tmp_path, Provider(), builder_model="openrouter:some/dear-model").models()


def test_the_request_carries_the_price_ceiling_and_no_temperature(tmp_path):
    provider = Provider()
    asyncio.run(route(tmp_path, provider).complete("examine", "x", max_tokens=100))
    body, = provider.bodies
    assert body["provider"] == {"max_price": {"prompt": 0.2, "completion": 1.2}} and "temperature" not in body
    assert body["max_tokens"] == 4100 and body["reasoning_effort"] == "low"


def test_calls_at_the_same_time_cannot_pass_the_cap_together(tmp_path):
    provider = Provider(cost=0.3)
    router = route(tmp_path, provider, cap=1.0)

    async def go():
        return await asyncio.gather(*(router.complete("implement", "x", call=For("run"), max_tokens=32_000) for _ in range(4)))
    answers = asyncio.run(go())
    assert len(paid(provider)) == 3 and spent(router) == pytest.approx(0.9)  # each may cost 0.32, so a fourth does not fit
    assert sum(a.provider != "openrouter" or a.requested_model.endswith(":free") for a in answers) == 1 and not router.store.stopped("run")


@pytest.mark.parametrize("options", [{"cost": None}, {"breaks": True}])
def test_a_price_that_nobody_stated_counts_as_the_most_it_can_be(tmp_path, options):
    router = route(tmp_path, Provider(**options))
    asyncio.run(router.complete("implement", "x", call=For("run"), max_tokens=32_000))
    assert 0.32 < spent(router) < 0.33 and not router.store.stopped("run")
    asyncio.run(router.complete("plan", "x", call=For("run")))  # the run goes on


def test_a_refused_call_costs_nothing_and_a_free_model_answers(tmp_path):
    provider = Provider(status=402)
    router = route(tmp_path, provider)
    answer = asyncio.run(router.complete("implement", "x"))
    assert spent(router) == 0 and answer.requested_model != BUILDER.partition(":")[2]


def test_a_connection_that_never_opened_costs_nothing(tmp_path):
    class Closed(Provider):
        async def handle_async_request(self, request):
            if "openrouter" in str(request.url):
                raise httpx2.ConnectError("certificate refused")
            return await super().handle_async_request(request)
    router = route(tmp_path, Closed())
    asyncio.run(router.complete("implement", "x"))
    assert spent(router) == 0


class Down(Provider):
    """Every free model answers with this status, or the first `fails` of its calls do."""

    def __init__(self, free=503, fails=10**6, **more):
        super().__init__(**more)
        self.free, self.fails = free, fails

    async def handle_async_request(self, request):
        answer = await super().handle_async_request(request)
        model = self.bodies[-1]["model"]
        if model in (BUILDER.partition(":")[2], EXAMINER.partition(":")[2]) or self.fails <= 0:
            return answer
        self.fails -= 1
        return httpx2.Response(self.free, json={"error": {"message": "overloaded"}})


@pytest.mark.parametrize("status", [503, 429])
@pytest.mark.parametrize("stage, name", [("interview", EXAMINER), ("mold", BUILDER), ("plan", BUILDER)])
def test_the_paid_model_steps_in_when_every_free_one_has_failed(tmp_path, stage, name, status):
    provider = Down(status, cost=0.04)
    router = route(tmp_path, provider)
    began = router.clock()
    answer = asyncio.run(router.complete(stage, "x", call=For(run_id="r", entry_id="e")))
    asked = [b["model"] for b in provider.bodies]
    assert f"openrouter:{answer.requested_model}" == name and len(asked) == len(router.candidates(stage)) and router.clock() - began < 30
    row = router.store.one("SELECT stage, model, outcome, cost_usd, entry_id FROM model_calls WHERE model=?", name)
    assert (row["stage"], row["outcome"], row["cost_usd"], row["entry_id"]) == (stage, "ok", 0.04, "e")  # in the ledger like any other call


def test_one_failure_is_still_answered_by_the_next_free_model(tmp_path):
    router = route(tmp_path, Down(fails=1))
    for stage in ("interview", "mold", "plan"):
        asyncio.run(router.complete(stage, "x"))
    assert spent(router) == 0


def test_a_free_model_that_is_only_busy_this_minute_is_waited_for(tmp_path):
    provider = Provider()
    router = route(tmp_path, provider)
    for _ in range(40):  # more than both light models take in a minute
        asyncio.run(router.complete("interview", "x"))
    assert spent(router) == 0


def test_free_models_at_the_end_of_their_day_let_the_paid_one_in(tmp_path):
    router = route(tmp_path, Provider())
    router.clock.now += 7200  # the test clock starts at midnight in California, where Google's day begins
    for name in router.candidates("mold")[:-1]:
        for _ in range(router._limits(name).rpd):
            router.store.add_model_call(at=router.clock() - 90, run_id=None, product_id=None, entry_id=None, request_id=None, stage="mold", model=name,
                                        input_tokens=1, output_tokens=1, cost_usd=0.0, latency_ms=1, outcome="ok", note="")
    assert f"openrouter:{asyncio.run(router.complete('mold', 'x')).requested_model}" == BUILDER


@pytest.mark.parametrize("cap", [None, 0.0, 0.2])
def test_the_fallback_stays_within_the_cap(tmp_path, cap):
    """A specification of 24,000 tokens can cost 0.24 USD. A cap that does not cover it lets no paid call out."""
    provider = Down()
    with pytest.raises(NoModel):
        asyncio.run(route(tmp_path, provider, cap).complete("mold", "x", max_tokens=24_000))
    assert not paid(provider)


def test_the_fallback_has_time_to_write_a_whole_specification(tmp_path):
    waits = {}

    class Slow(Down):
        async def handle_async_request(self, request):
            answer = await super().handle_async_request(request)
            waits[self.bodies[-1]["model"]] = request.extensions["timeout"]["read"]
            return answer
    asyncio.run(route(tmp_path, Slow()).complete("mold", "x"))
    assert waits.pop(BUILDER.partition(":")[2]) == 480 and max(waits.values()) <= 180


def test_the_cap_holds_over_all_runs_and_after_a_restart(tmp_path):
    provider = Provider(cost=0.3)
    router = route(tmp_path, provider, cap=0.5)
    asyncio.run(router.complete("implement", "x", call=For("one"), max_tokens=32_000))
    again = Router(router.settings, router.store, transport=provider)
    asyncio.run(again.complete("implement", "x", call=For("two"), max_tokens=32_000))
    assert len(paid(provider)) == 1 and spent(router) == pytest.approx(0.3)


def test_the_settings_refuse_a_cap_above_three_dollars():
    assert Settings.from_env({"HARNESS_PAID_CAP_USD": "3"}).paid_cap_usd == 3
    for wrong in ("3.01", "-1", "nan"):
        with pytest.raises(ValueError, match="HARNESS_PAID_CAP_USD"):
            Settings.from_env({"HARNESS_PAID_CAP_USD": wrong})


@pytest.mark.parametrize("key,cap", [
    ({"limit": 3, "limit_remaining": 3}, 3.0), ({"limit": 3, "limit_remaining": 2.4567}, 2.45), ({"limit": 10, "limit_remaining": 9}, 3.0),
    ({"limit": 0, "limit_remaining": 0}, 0.0), ({"limit": 3, "limit_remaining": -0.2}, 0.0), ({"limit": None, "limit_remaining": None}, 0.0), ({}, 0.0)])
def test_the_cap_is_never_higher_than_what_the_key_has_left(key, cap):
    """A key without a stated limit gets no cap either: then nobody but the harness would hold the spending down."""
    assert highest_cap(key) == cap
