"""Rebuild a new app from recorded discovery. Uses free models and stops at the local gate."""

import asyncio
import json
import logging
import re
import sys
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from harness.builder import AiderBuilder
from harness.config import Settings
from harness.discovery import Findings
from harness.forge import DirectoryForge
from harness.gateway import Gateway
from harness.models import require_distinct
from harness.pipeline import Folder, Pipeline
from harness.redact import redact_text
from harness.routing import Router
from harness.store import Store


class LocalIssues(DirectoryForge):
    def create_issue(self, repository, title, body):
        issues = self.base / "issues"
        issues.mkdir(exist_ok=True)
        number = len(list(issues.glob("*.md"))) + 1
        (issues / f"{number}.md").write_text(f"# {title}\n\n{body}", encoding="utf-8")
        return f"#{number}"


class GateOnly(Pipeline):
    async def _commit(self, order, product, message, issue, empty=False):
        return await asyncio.to_thread(self.forge.git.commit, product, message, issue=issue,
                                       run_id=order["run_id"], empty=empty)


def write(path, value):
    path.write_text(redact_text(json.dumps(value, indent=2, ensure_ascii=False)), encoding="utf-8")


async def main(source, output):
    output.mkdir(parents=True, exist_ok=True)
    marker = output / "started.txt"
    if not marker.exists():
        marker.write_text(str(time.time()), encoding="ascii")
    started = float(marker.read_text(encoding="ascii"))
    prior = json.loads((output / "report.json").read_text(encoding="utf-8")) if (output / "report.json").is_file() else {}
    store = Store(output / "state" / "harness.sqlite3")
    settings = Settings.from_env()
    require_distinct(settings)
    router = Router(settings, store, transient_cooldown_cap_s=20)
    req = json.loads((source / "request.json").read_text(encoding="utf-8"))
    findings = Findings(**json.loads((source / "findings.json").read_text(encoding="utf-8")))
    order, created = store.create_order(order_id="local-recorded-order", run_id="local-recorded-run",
                                  product_id=None, kind="new_product", client_name="Larkspur Pantry",
                                  request_text=req["request_text"], virtual_now=req["virtual_now"], public={"world": {}}, input_hash="offline")
    for line in (source / "conversation.jsonl").read_text(encoding="utf-8").splitlines() if created else ():
        row = json.loads(line)
        store.add_answer(order, row["person"], row["question"], row["answer"], row.get("why", "recorded discovery"))
    folder = Folder(output / "orders", order["order_id"])
    folder.write("findings", asdict(findings))
    outcome = {"gate": "NOT TESTED", "stage": "mold", "build_seconds": prior.get("build_seconds")}
    try:
        # Leave time to write a report even if retry or provider cooldown exhausts the budget.
        async with asyncio.timeout(3300), Gateway(router).serving() as gateway:
            pipe = GateOnly(output, store, None, router, gateway, None, lambda: LocalIssues(output / "repos"),
                            AiderBuilder(gateway, limit_s=420))
            pipe.forge = pipe.open_forge()
            mold = folder.read("mold")
            if mold is None:
                async with pipe._stage(order, "mold", route="mold") as entry:
                    mold = folder.write("mold", await pipe._discovery(order, folder, None, findings, entry).make_mold("1.0.0"))
            outcome["stage"] = "plan"
            repository, product = await pipe._home(order, folder, mold, findings)
            outcome["stage"] = "implement"
            building = time.monotonic()
            examined = asyncio.create_task(pipe._examine(order, folder, mold, findings))
            try:
                try:
                    await pipe._implement(order, folder, mold, product)
                finally:
                    outcome["build_seconds"] = round((outcome["build_seconds"] or 0) + time.monotonic() - building, 2)
                outcome["stage"] = "examine"
                checks = await examined
            finally:
                if not examined.done():
                    examined.cancel()
                    await asyncio.gather(examined, return_exceptions=True)
            outcome["stage"] = "gate"
            outcome["app_commit"] = await pipe._gate(order, folder, mold, findings, checks, repository, product)
            outcome["gate"] = "PASS"
    except Exception as error:
        if outcome["stage"] == "gate":
            outcome["gate"] = "BLOCK"
        outcome["error"] = redact_text(f"{type(error).__name__}: {error}")
    finally:
        outcome["wall_seconds"] = round(time.time() - started, 2)
        rows = store.all("SELECT stage,model,outcome,latency_ms,note FROM model_calls ORDER BY call_id")
        for row in rows:
            note = row.pop("note") or ""
            match = re.search(r"HTTP (\d{3})|Timeout\w*|empty answer|cut off", note, re.I)
            row["error_category"] = match[0] if match else ("other" if row["outcome"] == "failed" else None)
        outcome["model_calls"] = rows
        outcome["model_errors"] = dict(Counter(row["error_category"] for row in rows if row["error_category"]))
        write(output / "report.json", outcome)
        print(json.dumps({k: v for k, v in outcome.items() if k not in ("model_calls", "error")}), flush=True)
        store.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
