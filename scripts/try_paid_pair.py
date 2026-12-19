"""One small call to each configured model of the pair, with the code and the limits of a real run. Prints no key and no text of the answer."""

import asyncio
import tempfile
from dataclasses import replace
from pathlib import Path

from harness.config import Settings
from harness.models import ModelError, require_distinct
from harness.routing import Router
from harness.store import Store
from key_budget import highest_cap, read_key


async def main() -> None:
    settings = Settings.from_env()
    allowed = highest_cap(read_key(settings.openrouter_api_key))
    if not settings.paid_cap_usd or settings.paid_cap_usd > allowed:
        raise SystemExit(f"No call made: the cap is {settings.paid_cap_usd}, and the key allows {allowed} USD. Run scripts/key_budget.py.")
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "try.sqlite3")
        for stage, name in zip(("implement", "examine"), require_distinct(settings)):
            # 5 cents is the most that one try may cost; the real price is far below one cent.
            router = Router(replace(settings, paid_cap_usd=min(0.05, settings.paid_cap_usd or 0)), store, routes={stage: (name,)})
            try:
                if name not in router.candidates(stage):
                    raise ModelError("not allowed: no cap, no known price, or no key")
                answer = await router.complete(stage, 'Return only this JSON: {"ok": true}', max_tokens=2_000, patience_s=60, timeout_s=50,
                                               avoid=[n for n in router.candidates(stage) if n != name])
                print(f"ok {name}: {answer.input_tokens} tokens in, {answer.output_tokens} out, {answer.cost_usd} USD, {answer.latency_ms} ms")
            except ModelError as error:
                print(f"FAILED {name}: {str(error)[:200]}")
        print("counted in total, USD:", round(store.one("SELECT COALESCE(SUM(cost_usd),0) AS usd FROM model_calls")["usd"], 6))
        store.close()


if __name__ == "__main__":
    asyncio.run(main())
