"""One whole rehearsal in one container: the real harness and real free models against the synthetic world.

    python scripts/rehearse.py [minutes]      state and evidence stay in SIMHOURS_WORKDIR

Each finished stage is printed with its result, time and models; rehearsal.json and stages.md hold all of them. Gemini Flash gets at most
HARNESS_REHEARSE_FLASH_CALLS calls per model (default 4), because its 20 daily calls are shared with the next graded run.

Products go to plain Git remotes in the same folder unless HARNESS_REHEARSE_ON_GITHUB=1. No Sim Hours run is involved.
"""

import asyncio
import base64
import dataclasses
import json
import os
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rehearsal_world import play  # noqa: E402

from harness.config import Settings  # noqa: E402
from harness.evidence import reconcile  # noqa: E402
from harness.redact import configure_logging  # noqa: E402
from harness.routing import LIMITS  # noqa: E402
from harness.server import Harness  # noqa: E402

TOKENS = "COUNT(*) AS calls, SUM(outcome!='ok') AS failed_calls, COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens"


def spare_flash(calls: int) -> None:
    for name, limits in LIMITS.items():
        if name.startswith("gemini:") and "lite" not in name:
            LIMITS[name] = dataclasses.replace(limits, rpd=min(calls, limits.rpd or calls))


def stages(store, done_only: bool = False) -> list[dict]:
    """One entry per stage from the ledger, with every model call that it made, also the failed ones."""
    rows = store.all("SELECT entry_id, order_id, stage, issue, outcome, started_at, duration_ms, note FROM ledger ORDER BY started_at, rowid")
    return [{"stage": r["stage"], "order": r["order_id"], "issue": r["issue"], "result": r["outcome"], "seconds": round((r["duration_ms"] or 0) / 1000, 1),
             "started_at": r["started_at"], "models": store.all(f"SELECT model, {TOKENS} FROM model_calls WHERE entry_id=? GROUP BY model ORDER BY model", r["entry_id"]),
             "note": r["note"]} for r in rows if not (done_only and r["outcome"] == "running")]


def consumption(store) -> list[dict]:
    """All calls of the rehearsal by model, also those that belong to no stage, such as reading customers' messages."""
    return store.all(f"SELECT model, {TOKENS}, COALESCE(SUM(entry_id IS NULL),0) AS outside_stages FROM model_calls GROUP BY model ORDER BY model")


def table(report: dict) -> str:
    def models(row):
        return "; ".join(f"{m['model'].partition(':')[2]} {m['calls']} ({m['failed_calls']} failed), {m['input_tokens']}+{m['output_tokens']} tokens" for m in row["models"]) or "none"
    return "\n".join(["| Stage | Result | Seconds | Models: calls, input+output tokens |", "|---|---|---|---|",
                      *(f"| {r['stage']} | {r['result']} | {r['seconds']} | {models(r)} |" for r in report["stages"]), "",
                      "| Model | Calls | Failed | Input | Output | Outside stages |", "|---|---|---|---|---|---|",
                      *(f"| {m['model']} | {m['calls']} | {m['failed_calls']} | {m['input_tokens']} | {m['output_tokens']} | {m['outside_stages']} |"
                        for m in report["models"])]) + "\n"


async def watch(store) -> None:
    shown = 0
    while True:
        finished = stages(store, done_only=True)
        for row in finished[shown:]:
            print(json.dumps({"stage_finished": row}), flush=True)
        shown = len(finished)
        await asyncio.sleep(2)


async def main(minutes: float) -> int:
    secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
    settings = Settings.from_env()
    remote = None if os.environ.get("HARNESS_REHEARSE_ON_GITHUB") == "1" else str(settings.workdir / "remotes")
    settings = dataclasses.replace(settings, registration_secret=secret, relay_key=None, relay_key_file=None, pipeline=True,
                                   local_world=True, git_remote=remote)
    configure_logging(settings.log_level)
    spare_flash(int(os.environ.get("HARNESS_REHEARSE_FLASH_CALLS", "4")))
    harness = Harness(settings)
    serving = asyncio.create_task(harness.serve())
    watching, began = None, time.monotonic()
    try:
        while not harness.server.started:
            if serving.done():
                serving.result()
            await asyncio.sleep(0.05)
        watching = asyncio.create_task(watch(harness.store))
        report = await play(f"http://127.0.0.1:{settings.port}/mcp", secret, minutes, webhook=harness.relay._accept_webhook)
    except Exception as error:  # what was measured until then is still worth keeping
        report = {"result": "FAIL", "why": f"{type(error).__name__}: {error}"[:500]}
    finally:
        if watching:
            watching.cancel()
        harness.server.should_exit = True
        await asyncio.gather(serving, return_exceptions=True)
    from harness.store import Store
    store = Store(settings.workdir / "state" / "harness.sqlite3")
    report |= {"records": reconcile(store, settings.workdir / "evidence"), "seconds": round(time.monotonic() - began, 1), "stages": stages(store),
               "models": consumption(store)}
    (settings.workdir / "stages.md").write_text(table(report), encoding="utf-8")
    (settings.workdir / "rehearsal.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return report["result"] != "PASS"


if __name__ == "__main__":
    sys.exit(asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 90)))
