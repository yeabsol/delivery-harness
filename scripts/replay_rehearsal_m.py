"""DIAGNOSTIC evidence, offline and without any model: the three versions that the builder wrote in rehearsal M, judged again by this harness.

The fields that the old harness had filled in are taken out of the saved checks again, so that the corrected code fills them in itself. Nothing is
released, and this does not replace a rehearsal. Run it inside the test image: python scripts/replay_rehearsal_m.py evidence/rehearsal-m/order
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import harness
from harness.approvals import check_approvals, note_units, settle_routes
from harness.checks import WAYS, Bench, base_records, check_checks
from harness.gateway import Gateway

TEAM = [{"id": "mara", "display_name": "Mara Lind", "role": "owner"}, {"id": "olek", "display_name": "Olek Brandt", "role": "treasurer"},
        {"id": "pia", "display_name": "Pia Noor", "role": "front desk"}]  # from the rehearsal's synthetic client


def versions(root: Path) -> list[tuple[str, str]]:
    return [(p.stem, p.read_text(encoding="utf-8")) for p in sorted((root / "versions").glob("*.py"))]


async def main(root: Path) -> None:
    saved = {n: json.loads((root / f"{n}.json").read_text(encoding="utf-8")) for n in ("mold", "checks", "findings")}
    tools, samples = saved["findings"]["tools"], saved["findings"]["samples"]
    rows = [json.loads(line) for line in (root / "conversation.jsonl").read_text(encoding="utf-8").splitlines()]
    texts = {f"Q{r['seq']}": r["answer"] for r in rows}
    mold = settle_routes(note_units(saved["mold"], tools, texts), tools, TEAM, texts, {f"Q{r['seq']}": r["person"] for r in rows})
    print("guard:", json.dumps({k: mold["guards"][0].get(k) for k in ("limit", "approval_route", "approvers", "unit", "approval_unit")}), "problems:", check_approvals(mold, tools))
    bases, checks = base_records(samples), []
    for about, group in saved["checks"].items():
        for check in group:
            for item in check["world"]:  # take out what the old harness had filled in from its one base record
                base = bases.get(item["tool"], {}).get("result")
                if isinstance(base, dict) and isinstance(item.get("result"), dict):
                    item["result"] = {k: v for k, v in item["result"].items() if v != base.get(k)}
        numbers = [c["id"] for c in group]
        done = check_checks({"checks": group}, rule_ids={r["id"] for r in mold["rules"]}, about=about, mold=mold, tools=tools, samples=samples)
        checks += [c | {"id": n} for c, n in zip(done, numbers, strict=True)]
    for name, code in versions(root):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "app"
            app.mkdir()
            for file in (Path(harness.__file__).parent / "skeleton" / "app").glob("*.py"):
                (app / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
            (app / "logic.py").write_text(code, encoding="utf-8")
            gateway = Gateway(None)
            async with gateway.serving(), Bench(Path(folder), gateway, mold, tools, samples, "1.0.0") as bench:
                results = [await bench.run(c, way) for c in checks for way in WAYS]
        failed = [r for r in results if not r.passed]
        print(f"{name}: {len(results) - len(failed)} of {len(results)} runs pass")
        for result in failed:
            print("  ", result.check_id, result.way, result.problems[:3])


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
