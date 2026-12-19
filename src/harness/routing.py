"""Which model does which stage, within the free limits, and what each call used.

Every stage has an ordered list of models. The first one that can take the call now gets it; a busy, failing or
used-up model is passed over. Each attempt is one row in `model_calls`, and the ledger adds those rows up.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx2

from .config import Settings
from .models import ModelAnswer, ModelError, ask, is_free, model_id, providers, resolve
from .store import RunStopped, Store, digest

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limits:
    """Requests and tokens per minute and per day. None: no limit known."""

    rpm: int = 10
    tpm: int | None = None
    rpd: int | None = None
    tpd: int | None = None
    reserves_output: bool = False  # the provider counts the allowed answer length before it answers
    longest: int | None = None  # longest answer that the provider lets a request allow
    price: tuple[float, float] | None = None  # paid: US dollars per million tokens in and out, the most that we accept
    thinking: int = 0  # room for hidden thinking on top of the answer, where the provider counts both together
    effort: str | None = None  # how much hidden thinking to ask for, where the provider's default is too much


# Read from the providers' own pages and headers on 14 and 15 December 2026, see planning/PLAN.md section 4.
GEMINI_FLASH = Limits(5, 250_000, 20, effort="low")  # by default it thought for minutes and cut its answer off (16 Dec)
GEMINI_LITE = Limits(15, 250_000, 500)
GROQ = Limits(10, 8_000, 100, 200_000, reserves_output=True, effort="low")  # its thinking used up the answer (19 Dec)
OPENROUTER_FREE = Limits(20, None, 50)
LIMITS = {
    "gemini:gemini-3.6-flash": GEMINI_FLASH, "gemini:gemini-3.8-flash": GEMINI_FLASH,
    "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free": OPENROUTER_FREE,
    "gemini:gemini-3.5-flash-lite": GEMINI_LITE, "gemini:gemini-3.1-flash-lite": GEMINI_LITE,
    "groq:openai/gpt-oss-120b": GROQ, "groq:qwen/qwen3.8-27b": Limits(10, 8_000, 100, 200_000, reserves_output=True, longest=1_000),
    # Paid, read from OpenRouter's public list on 19 December 2026. Used only if the settings name them as builder or examiner and set a cap.
    "openrouter:anthropic/claude-sonnet-5.5": Limits(20, price=(2.0, 10.0), effort="medium"),
    "openrouter:openai/gpt-5.6-luna": Limits(30, price=(0.2, 1.2), thinking=4_000, effort="low"),
}
# Nemotron is the agreed backup (D28). Gemini 3.8 Flash comes later because it was overloaded on three days.
STRONG = ("gemini:gemini-3.6-flash", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free",
          "gemini:gemini-3.5-flash-lite")
LIGHT = ("gemini:gemini-3.5-flash-lite", "gemini:gemini-3.1-flash-lite")
# Stage: models in order of preference, and why this order.
ROUTES: dict[str, tuple[tuple[str, ...], str]] = {
    "interview": (LIGHT, "many short calls, so a model with a large daily limit"),
    "mold": (STRONG, "one long answer on which everything else depends"),
    "plan": (LIGHT, "a short answer"),
    "implement": (STRONG, "the hardest stage; few, large calls"),
    "fix": (STRONG, "the same work as implement"),
    "examine": (("groq:openai/gpt-oss-120b", "gemini:gemini-3.8-flash"), "a different model from the builder, one rule at a time"),
    "review_check": (("groq:openai/gpt-oss-120b", "gemini:gemini-3.8-flash"), "the examiner looks at its own check again"),
    "read": (("gemini:gemini-3.1-flash-lite", "gemini:gemini-3.5-flash-lite", "groq:qwen/qwen3.8-27b"),
             "one short call per customer message, answered within seconds"),
}
EXAMINER_STAGES = frozenset({"examine", "review_check"})
# These stages belong to the free models. One of the paid pair helps only when all of them have failed or used up their day. The examiner's model
# takes the interview, because the review of the specification belongs to that stage and the builder's model may have written it.
FALLBACK = {"interview": "examiner_model", "mold": "builder_model", "plan": "builder_model"}
FALLBACK_TIMEOUT_S = 480  # a whole specification takes longer than 3 minutes to write, and a call that breaks off may still be charged


class NoModel(ModelError):
    """No model can take the call within the time allowed."""

    retry_after_s = 300  # an order waits for the limits to open again


@dataclass(frozen=True)
class For:
    """What a call belongs to. Everything in the records is found through these ids."""

    run_id: str | None = None
    product_id: str | None = None
    entry_id: str | None = None
    request_id: str | None = None


@dataclass
class _Health:
    closed_until: float = 0.0
    failures: int = 0


@dataclass
class Router:
    settings: Settings
    store: Store
    transport: httpx2.AsyncBaseTransport | None = None
    recordings: Path | None = None  # answers kept here are used again, so a rehearsal costs no quota
    routes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], Any] = asyncio.sleep
    max_calls_per_run: int = 600
    transient_cooldown_cap_s: float | None = None
    _health: dict[str, _Health] = field(default_factory=dict)
    _held: dict[int, tuple[str, int]] = field(default_factory=dict)  # calls on their way: model, tokens that they may use

    # --- choosing ------------------------------------------------------------------------------
    def candidates(self, stage: str) -> list[str]:
        first = {"implement": self.settings.builder_model, "fix": self.settings.builder_model,
                 "examine": self.settings.examiner_model, "review_check": self.settings.examiner_model}.get(stage)
        names = self.routes.get(stage) or ROUTES[stage][0]
        if stage in EXAMINER_STAGES and first and "flash-lite" in first.casefold():
            first = None
        known = providers(self.settings)
        # Free models, and one paid model that the settings name for this stage, if its price is known and a cap is set.
        found = [n for n in dict.fromkeys([*([first] if first else []), *names]) if n.partition(":")[0] in known and (is_free(n) or n == first and self._paid(n))]
        last = self._fallback(stage)
        if last and last not in found and last.partition(":")[0] in known:
            found.append(last)
        if stage in EXAMINER_STAGES:  # whoever may write the code never judges it
            builders = {model_id(n) for s in ("implement", "fix") for n in self.candidates(s)}
            found = [n for n in found if model_id(n) not in builders]
        return found

    def _fallback(self, stage: str) -> str | None:
        name = getattr(self.settings, FALLBACK[stage]) if stage in FALLBACK else None
        return name if name and self._paid(name) else None

    def _paid(self, name: str) -> bool:
        return bool(self.settings.paid_cap_usd) and not is_free(name) and self._limits(name).price is not None

    def _worst(self, name: str, size_bytes: int, max_tokens: int) -> float:
        """The most that this call can cost. No text has more tokens than bytes."""
        into, out = self._limits(name).price
        return (size_bytes * into + max_tokens * out) / 1_000_000

    def _cap_left(self) -> float:
        return (self.settings.paid_cap_usd or 0) - self.store.one("SELECT COALESCE(SUM(cost_usd),0) AS usd FROM model_calls")["usd"]

    def models(self) -> list[str]:
        return list(dict.fromkeys(n for stage in ROUTES for n in self.candidates(stage)))

    def _day_start(self, name: str) -> float:
        now = self.clock()
        if not name.startswith("gemini:"):
            return now - 86_400
        pacific = datetime.fromtimestamp(now, ZoneInfo("America/Los_Angeles"))  # Google resets at midnight there
        return (pacific - timedelta(hours=pacific.hour, minutes=pacific.minute, seconds=pacific.second)).timestamp()

    def used(self, name: str) -> dict[str, int]:
        """What counts against the limits, from our own records. A refused request counts as well."""
        def total(since: float) -> tuple[int, int]:
            row = self.store.one("""SELECT COUNT(*) AS n, COALESCE(SUM(COALESCE(input_tokens,0)+COALESCE(output_tokens,0)),0)
                AS t FROM model_calls WHERE model=? AND at>=? AND outcome!='recorded'""", name, since)
            return row["n"], row["t"]
        minute, day = total(self.clock() - 60), total(self._day_start(name))
        held = sum(tokens for model, tokens in self._held.values() if model == name)
        return {"minute": minute[0], "minute_tokens": minute[1] + held, "day": day[0], "day_tokens": day[1] + held}

    @staticmethod
    def _limits(name: str) -> Limits:
        return LIMITS.get(name) or (OPENROUTER_FREE if name.startswith("openrouter:") else Limits(60))

    def wait_for(self, name: str, tokens: int) -> float | None:
        """Seconds until this model can take a call of this size. None: not today, or never."""
        limits = self._limits(name)
        used = self.used(name)
        if (limits.tpm and tokens > limits.tpm or limits.rpd and used["day"] >= limits.rpd
                or limits.tpd and used["day_tokens"] + tokens > limits.tpd):
            return None
        wait = max(0.0, self._health.setdefault(name, _Health()).closed_until - self.clock())
        if used["minute"] >= limits.rpm or limits.tpm and used["minute_tokens"] + tokens > limits.tpm:
            oldest = self.store.one("SELECT MIN(at) AS at FROM model_calls WHERE model=? AND at>?", name, self.clock() - 60)
            wait = max(wait, (oldest["at"] or self.clock()) + 60.5 - self.clock())
        return wait

    # --- calling ---------------------------------------------------------------------------------
    async def complete(self, stage: str, prompt: str | list[dict[str, Any]], *, system: str | None = None,
                       call: For = For(), max_tokens: int = 4000, patience_s: float = 900, timeout_s: float = 180,
                       avoid: Sequence[str] = (), whole: bool = False) -> ModelAnswer:
        """Ask the first model that can answer, and move on when one fails, until the time is used up.
        With `whole`, an answer that was cut off counts as a failure."""
        names = [n for n in self.candidates(stage) if n not in avoid] or self.candidates(stage)
        size = len(system or "") + (len(prompt) if isinstance(prompt, str) else sum(len(str(t["content"])) for t in prompt))
        size_bytes = len((system or "").encode()) + (len(prompt.encode()) if isinstance(prompt, str) else sum(len(str(t["content"]).encode()) for t in prompt)) + 2_000
        until, last = self.clock() + patience_s, "no model is configured for this stage"
        fallback = self._fallback(stage)
        kept = self._recorded(stage, system, prompt)
        if kept:
            self._note(stage, kept.provider + ":" + kept.requested_model, call, "recorded", kept, 0)
            return kept
        while True:
            self._may_run(call.run_id)
            waits, sizes = {}, {}
            for name in names:
                limits = LIMITS.get(name, Limits())
                if limits.longest and max_tokens > limits.longest:
                    continue
                sizes[name] = int(size / 3.3) + (max_tokens if limits.reserves_output else 0)
                if not is_free(name) and self._worst(name, size_bytes, max_tokens + limits.thinking) > self._cap_left():
                    continue  # the cap does not cover this call for certain: the free models take over
                wait = self.wait_for(name, sizes[name])
                if wait is not None:
                    waits[name] = wait
            # A free model that has not failed is waited for; only its failure or the end of its day lets the paid one in.
            if fallback in waits and any(n != fallback and not self._health[n].failures for n in waits):
                del waits[fallback]
            if not waits:
                raise NoModel(f"{stage}: every model is used up for today or too small for this request; last: {last}")
            # A preferred model is worth a short wait; otherwise take whichever is free first.
            name = next((n for n, w in waits.items() if w <= min(10, patience_s / 4)), min(waits, key=waits.get))
            if self.clock() + waits[name] >= until:
                raise NoModel(f"{stage}: no model answered in time; last: {last}")
            if waits[name] > 0:
                await self.sleep(waits[name])
                continue  # look again: another call may have taken the place
            started, limits = self.clock(), self._limits(name)
            worst = None if is_free(name) else self._worst(name, size_bytes, max_tokens + limits.thinking)
            # The place is taken on disk before the call leaves. From `wait_for` to here nothing waits.
            reserved = self.store.reserve_model_call(
                dict(at=started, run_id=call.run_id, product_id=call.product_id, entry_id=call.entry_id, request_id=call.request_id, stage=stage,
                     model=name, cost_usd=0.0 if worst is None else worst),
                day=self._day_start(name), per_day=limits.rpd, per_minute=limits.rpm, per_run=self.max_calls_per_run,
                paid_cap=None if worst is None else self.settings.paid_cap_usd or 0.0)
            if reserved is None:
                await self.sleep(0.05)
                continue
            self._held[reserved] = name, sizes[name]
            try:
                provider, model = resolve(self.settings, name)
                answer = await ask(provider, model, prompt, system=system, max_tokens=max_tokens + limits.thinking,
                                   temperature=0 if worst is None else None, effort=limits.effort, ceiling=limits.price,
                                   timeout_s=max(1.0, min(max(timeout_s, FALLBACK_TIMEOUT_S) if name == fallback else timeout_s, until - started)), transport=self.transport,
                                   may_leave=lambda: self._may_leave(call.run_id))
                if not answer.text.strip():
                    raise ModelError(f"{name}: empty answer ({answer.finish})")
                if whole and answer.finish == "length":
                    raise ModelError(f"{name}: the answer was cut off after {answer.output_tokens} tokens")
            except RunStopped:  # nothing left, so nothing is counted
                self.store.drop_model_call(reserved)
                raise
            except ModelError as error:
                last = str(error)
                self._close(name, error)
                self._note(stage, name, call, "failed", None, self.clock() - started, last, reserved, worst)
                log.warning("%s: %s", stage, last[:200])
                continue
            finally:
                self._held.pop(reserved, None)
            self._health[name] = _Health()
            self._note(stage, name, call, "ok", answer, answer.latency_ms / 1000, reserved=reserved, worst=worst)
            self._record(stage, system, prompt, answer)
            return answer

    async def complete_json(self, stage: str, prompt: str, check: Callable[[Any], Any], *, tries: int = 3, **options) -> Any:
        """Ask for JSON and let `check` turn it into the result. Its ValueError goes back to the model."""
        turns: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        small = all(LIMITS.get(n, Limits()).tpm and LIMITS[n].tpm < 20_000 for n in self.candidates(stage)[:1])
        for attempt in range(tries):
            answer = await self.complete(stage, turns, **options)
            try:
                if answer.finish == "length":
                    raise ValueError("the answer was cut off; give a shorter one")
                return check(read_json(answer.text))
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                problem = f"{type(error).__name__}: {error}"[:1500]
                log.warning("%s: unusable answer from %s: %s", stage, answer.requested_model, problem[:300])
                turns = [turns[0], {"role": "assistant", "content": answer.text[:12_000]},
                         {"role": "user", "content": f"That cannot be used. {problem}\nSend the complete corrected JSON only."}]
                if small:  # no room for the old answer next to the new one
                    turns = [{"role": "user", "content": f"{prompt}\n\nAn earlier answer could not be used: {problem[:600]}"}]
        raise ModelError(f"{stage}: no usable answer after {tries} tries; last problem: {problem}")

    def _may_run(self, run_id: str | None) -> None:
        if reason := self.store.stopped(run_id):
            raise RunStopped(f"run {run_id} is stopped: {reason}")
        used = self.store.one("""SELECT COUNT(*) AS n, COALESCE(SUM(cost_usd),0) AS usd, COALESCE(SUM(cost_usd IS NULL),0) AS unknown
            FROM model_calls WHERE run_id=?""", run_id)
        budget = self.settings.budget_usd
        if run_id and used["unknown"]:  # an unknown price is not zero, so nobody can say that the budget holds
            self.store.stop_run(run_id, "a paid model call did not say what it cost")
            raise RunStopped(f"run {run_id} made a paid call without a known price")
        if run_id and (used["n"] >= self.max_calls_per_run or budget and used["usd"] >= budget):
            self.store.stop_run(run_id, "the model budget of this run is used up")
            raise RunStopped(f"run {run_id} has used its model budget")

    def _may_leave(self, run_id: str | None) -> None:
        if reason := self.store.stopped(run_id):
            raise RunStopped(f"run {run_id} is stopped: {reason}")

    def _close(self, name: str, error: ModelError) -> None:
        health = self._health.setdefault(name, _Health())
        health.failures += 1
        stated = re.search(r"[0-9.]+", error.quota.get("retry-after", ""))
        if error.status in (400, 401, 403, 404):  # this will not get better by itself
            pause = 3600.0
        elif self.transient_cooldown_cap_s is not None and not stated:
            pause = min(2.0 ** min(health.failures, 10), self.transient_cooldown_cap_s)
        elif "Timeout" in str(error):  # trying it again at once would cost the same minutes again
            pause = float(stated.group()) if stated and self.transient_cooldown_cap_s is not None else 900.0
        else:
            pause = float(stated.group()) if stated else min(15.0 * 2 ** (health.failures - 1), 300)
        health.closed_until = self.clock() + pause

    def _note(self, stage: str, name: str, call: For, outcome: str, answer: ModelAnswer | None, seconds: float,
              note: str = "", reserved: int | None = None, worst: float | None = None) -> None:
        free = is_free(name) or outcome == "recorded"
        # A refused request is not charged. One that broke off may have been: it counts with the most that it can have cost.
        refused = outcome != "ok" and re.search(r"answered HTTP \d|: Connect(?:Error|Timeout)$", note)  # or no connection was ever made
        told = answer.cost_usd if answer and answer.cost_usd is not None else worst
        if not free and not refused and told is worst and worst is not None:
            note = f"price not stated, counted as the most it can be. {note}"
        result = dict(input_tokens=answer.input_tokens if answer else None, output_tokens=answer.output_tokens if answer else None,
                      cost_usd=0.0 if free or refused else told, latency_ms=round(seconds * 1000), outcome=outcome, note=note[:500])
        if reserved is not None:
            return self.store.settle_model_call(reserved, **result)
        self.store.add_model_call(at=self.clock(), run_id=call.run_id, product_id=call.product_id, entry_id=call.entry_id,
                                  request_id=call.request_id, stage=stage, model=name, **result)

    # --- recorded answers ---------------------------------------------------------------------------
    def _file(self, stage, system, prompt) -> Path | None:
        return self.recordings / f"{stage}-{digest([stage, system, prompt])[:24]}.json" if self.recordings else None

    def _recorded(self, stage, system, prompt) -> ModelAnswer | None:
        file = self._file(stage, system, prompt)
        return ModelAnswer(**json.loads(file.read_text(encoding="utf-8"))) if file and file.exists() else None

    def _record(self, stage, system, prompt, answer: ModelAnswer) -> None:
        if file := self._file(stage, system, prompt):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(answer.record(), indent=1), encoding="utf-8")


def read_json(text: str) -> Any:
    """The JSON value in an answer, with or without a code fence or words around it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fenced = re.search(r"```(?:json)?\s*\n(.*)\n```", text, re.S)
    text = fenced.group(1) if fenced else text
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("there is no JSON in the answer")
    return json.JSONDecoder().raw_decode(text[start:])[0]
