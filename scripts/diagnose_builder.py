"""DIAGNOSTIC, not release evidence: can a real builder model work with the approval record?

    python scripts/diagnose_builder.py <folder with rehearsal_l.json> <folder for the results>

Uses the recorded specification and checks of rehearsal L (synthetic client), one real builder, the real jail and the real gateway. No Sim Hours,
no GitHub, no deployment, no gate decision. By default only the OpenRouter backup model is used, whose daily quota is separate from Gemini's.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from dataclasses import replace
from pathlib import Path

from harness.builder import INSTRUCTIONS, LOGIC, AiderBuilder, BuildFailed, problems_in
from harness.checks import Bench, check_checks, money_tools
from harness.config import Settings
from harness.discovery import Discovery, Findings, answers_text, describe_tools, samples_text
from harness.gateway import Gateway
from harness.mold import check_approvals
from harness.pipeline import SKELETON
from harness.routing import For, Router
from harness.store import Store

sys.path.insert(0, str(Path(__file__).parent))
from rehearsal_world import RehearsalWorld  # noqa: E402

MODELS = ("openrouter:nvidia/nemotron-3-ultra-550b-a55b:free",)


class Practice:
    """The practice copy of the synthetic client, without a network."""

    def __init__(self):
        self.copy = RehearsalWorld().practice

    async def call(self, name, arguments=None, idempotency_key=None):
        return self.copy.call(name, arguments)


def accepted(data, mold):
    found = []
    for name, check in data["checks"].items():
        about = name.partition("-")[0]
        for number, one in enumerate(check if isinstance(check, list) else [check], 1):
            try:
                found += [c | {"id": one.get("id") or f"{about}-{number}"} for c in check_checks(
                    {"checks": [one]}, rule_ids={r["id"] for r in mold["rules"]}, about=about, mold=mold, tools=data["tools"], samples=data["samples"])]
            except ValueError as error:
                print(f"left out {name} {number}: {str(error)[:160]}", flush=True)
    return found


async def main(fixtures: Path, results: Path) -> int:
    data = json.loads((fixtures / "rehearsal_l.json").read_text(encoding="utf-8"))
    mold = data["mold"] | {"version": "1.0.0", "guards": [data["mold"]["guards"][0] | {"rules": ["R7", "R8", "R9"], "currency": "USD"}]}
    if wrong := check_approvals(mold, data["tools"]):
        sys.exit(f"the specification is not settled: {wrong}")
    found = Findings(tools=data["tools"], samples=data["samples"])
    unknown = await Discovery(None, None, Practice(), {"order_id": "diagnostic"}, None, found, lambda f: None).complete_samples()
    print(f"answers never seen: {unknown}", flush=True)
    data["samples"] = found.samples
    checks, work = accepted(data, mold), results / "work"
    store = Store(results / "state" / "diagnostic.sqlite3")
    router = Router(replace(Settings.from_env(), builder_model=MODELS[0]), store, routes={"implement": MODELS, "fix": MODELS}, max_calls_per_run=6)
    product = work / "product"
    shutil.rmtree(product, ignore_errors=True)
    shutil.copytree(SKELETON, product, ignore=shutil.ignore_patterns("__pycache__"))
    (product / "mold").mkdir()
    (product / "mold" / "mold.json").write_text(json.dumps(mold, indent=1), encoding="utf-8")
    (product / "mold" / "services.md").write_text(
        f"# The client's services\n\n{describe_tools(data['tools'], text=400)}\n\n## What each service answers\n\n{answers_text(data['tools'], data['samples'])}\n\n## Real answers of the practice copy\n\n{samples_text(data['samples'], limit=1500)}\n", encoding="utf-8")
    report = {"kind": "DIAGNOSTIC, not release evidence", "checks": len(checks), "rounds": []}
    async with Gateway(router).serving() as gateway:
        task = f"{INSTRUCTIONS}\n\nISSUE 1: the whole product. Every rule of the mold must work now. Send the complete file app/logic.py."
        for stage in ("implement", "fix"):
            began = time.monotonic()
            try:
                code = await AiderBuilder(gateway).run(stage, product, work / "shop", task, For("diagnostic", "diagnostic", stage, "diagnostic"))
            except BuildFailed as error:
                report["rounds"].append({"stage": stage, "problem": str(error)[-400:]})
                break
            (product / LOGIC).write_text(code, encoding="utf-8")
            (results / f"logic-{stage}.py").write_text(code, encoding="utf-8")
            wrong, runs = problems_in(code), []
            if not wrong:
                async with Bench(product, gateway, mold, data["tools"], data["samples"], "1.0.0") as bench:
                    money = money_tools(data["tools"], mold)
                    for check in (c for c in checks if not c.get("builtin")):
                        for way in ("plain", "repeat", "fault") if any(c["tool"] in money for c in check["expect"]["calls"]) else ("plain", "repeat"):
                            runs.append(await bench.run(check, way))
            failed = [r for r in runs if not r.passed]
            report["rounds"].append({"stage": stage, "seconds": round(time.monotonic() - began), "code_problems": wrong, "names_the_action": "approves=" in code, "runs": len(runs), "failed": len(failed),
                                     "problems": sorted({f"{r.check_id}: {p}"[:260] for r in failed for p in r.problems})})
            print(json.dumps(report["rounds"][-1], indent=1), flush=True)
            if runs and not failed:
                break
            task = f"{INSTRUCTIONS}\n\nThe product was tested and breaks rules. Correct app/logic.py.\n- " + "\n- ".join(wrong or report["rounds"][-1]["problems"][:12])
    report["model_calls"] = store.all("SELECT model, stage, outcome, input_tokens, output_tokens FROM model_calls ORDER BY call_id")
    (results / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps(report["model_calls"], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]))))
