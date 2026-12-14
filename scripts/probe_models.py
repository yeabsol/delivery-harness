"""Live check of the candidate models. Sends one tiny synthetic question to each; uses real quota.

    docker compose run --rm --entrypoint python harness scripts/probe_models.py [--list]
"""

import asyncio
import json
import sys

from harness.config import Settings
from harness.models import ModelError, ask, list_models, providers, require_distinct, resolve
from harness.timeutil import utc_now_iso

QUESTION = "Reply with exactly one word: ready"


async def main() -> dict:
    settings = Settings.from_env()
    report = {"live": True, "at": utc_now_iso(), "providers": sorted(providers(settings)), "answers": {}}
    if not report["providers"]:
        return report | {"result": "BLOCKED", "reason": "no model provider has a key"}
    if "--list" in sys.argv:
        report["models"] = {name: await list_models(p) for name, p in providers(settings).items() if p.dialect == "openai"}
        return report | {"result": "PASS"}
    try:
        chosen = dict(zip(("builder", "examiner"), require_distinct(settings)))
    except ModelError as error:
        return report | {"result": "BLOCKED", "reason": str(error)}
    ok = True
    for role, name in chosen.items():
        try:
            provider, model = resolve(settings, name)
            # Reasoning models spend hidden tokens first, so leave room for the visible word.
            answer = await ask(provider, model, QUESTION, max_tokens=512)
            report["answers"][role] = answer.record()
            ok = ok and "ready" in answer.text.lower()
        except ModelError as error:
            ok = False
            report["answers"][role] = {"model": name, "error": str(error), "status": error.status, "quota": error.quota}
    return report | {"result": "PASS" if ok else "FAIL"}


if __name__ == "__main__":
    report = asyncio.run(main())
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["result"] == "PASS" else 1)
