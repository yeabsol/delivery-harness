import asyncio
import json
import logging
import math
import os
import tempfile
import time
from pathlib import Path

from harness.config import Settings
from harness.interim import interim_router, interpretation_prompt
from harness.interim_policy import TicketFacts
from harness.routing import For
from harness.store import Store

MESSAGES = (
    "The jacket has its tags, tried it indoors only, and I would like a refund.",
    "Our headlamp arrived cracked. Can you send a replacement?",
    "These boots are unworn. Could I exchange them because they are the wrong size?",
    "The unused tent is in the original packaging. I would like store credit.",
    "I got the cook kit as a gift. Can I return just the unused pan?",
    "The camp stove flared up and burned my hand. What should I do?",
    "The gloves are unused, but one part of the set is missing.",
    "I bought this stove last month. Can you find my order?",
)

async def main():
    if not os.environ.get("GEMINI_API_KEY"):
        print(json.dumps({"status":"blocked","reason":"no dedicated Gemini key"}))
        return
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as area:
        store = Store(Path(area) / "probe.sqlite3")
        router = interim_router(Settings.from_env(), store)
        async def one(index):
            await asyncio.sleep((index // 4) * 16)
            start = time.monotonic()
            try:
                await router.complete_json("read", interpretation_prompt(MESSAGES[index % len(MESSAGES)]),
                    TicketFacts.model_validate, tries=1, call=For("synthetic-capacity-check", "synthetic", request_id=str(index)),
                    max_tokens=420, patience_s=25, timeout_s=10)
                return True, round(time.monotonic() - start, 3)
            except Exception:
                return False, round(time.monotonic() - start, 3)
        results = await asyncio.gather(*(one(n) for n in range(40)))
        passed = sorted(s for ok,s in results if ok)
        models = store.all("SELECT model,outcome,COUNT(*) AS calls FROM model_calls GROUP BY model,outcome")
        print(json.dumps({"planned":40,"batch_size":4,"batch_interval_seconds":16,"valid_answers":len(passed),
            "max_success_seconds":max(passed,default=None),"p95_success_seconds":passed[math.ceil(.95*len(passed))-1] if passed else None,
            "model_calls":models}))
        store.close()
asyncio.run(main())
