"""Replay the archived rehearsals M, N and O offline: valid tests and uncovered rules, before and after Track A.

BEFORE: every archived check, as the examiner wrote it, through the validator of 5606265 (the examiner's own records).
AFTER:  the expected outcome of every archived check, re-expressed as a template on a bundle of real discovery records
        (scripts/legacy_templates.py), through the Track A validation and the same validator. No model is called: this
        shows what the harness's data does to the archived situations, not what a live examiner writes.
Usage: python scripts/replay_track_a.py ARCHIVE_M ARCHIVE_N ARCHIVE_O [--bench] [--json FILE]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import harness  # noqa: E402
from harness.approvals import note_units, settle_routes  # noqa: E402
from harness.bundles import BundleError, build_bundles  # noqa: E402
from harness.checks import WAYS, Bench, check_checks  # noqa: E402
from harness.gateway import Gateway  # noqa: E402
from harness.mold import preserve_transitions  # noqa: E402
from harness.templates import make_check, uncovered  # noqa: E402
from legacy_templates import Unconvertible, to_template  # noqa: E402


def archive(root: Path, label: str):
    order = root / "order"
    mold, findings, checks = [json.loads((order / f"{n}.json").read_text(encoding="utf-8")) for n in ("mold", "findings", "checks")]
    transcripts = sorted((root / "records" / "conversations").rglob("*.jsonl"))
    if label == "M":
        transcripts = [order / "conversation.jsonl"]
    rows = [json.loads(line) for path in transcripts for line in path.read_text(encoding="utf-8").splitlines() if line]
    texts = {f"Q{r['seq']}": r["answer"] for r in rows}
    mold = preserve_transitions(mold, findings["tools"], texts, set())
    if label == "M":
        from rehearsal_world import PEOPLE
        mold = settle_routes(note_units(mold, findings["tools"], texts), findings["tools"], PEOPLE, texts,
                             {f"Q{r['seq']}": r["person"] for r in rows})
    return order, mold, findings, checks


def validate(check, mold, findings):
    return check_checks({"checks": [deepcopy(check)]}, rule_ids={r["id"] for r in mold["rules"]}, about=check["rules"][0],
                        mold=mold, tools=findings["tools"], samples=findings["samples"])[0]


def summary(mold, findings, tests: dict[str, list], valid: dict[str, list]):
    """Per rule: tests written, valid, uncovered behaviours."""
    lacking = uncovered(mold, findings["tools"], valid)
    return {r["id"]: {"tests": len(tests.get(r["id"], [])), "valid": len(valid.get(r["id"], [])),
                      "uncovered": lacking.get(r["id"], [])} for r in mold["rules"]}


def run(label: str, root: Path):
    order, mold, findings, checks = archive(root, label)
    tools, samples = findings["tools"], findings["samples"]
    before_valid, before_why = {r["id"]: [] for r in mold["rules"]}, {}
    after_valid, after_why = {r["id"]: [] for r in mold["rules"]}, {}
    bundles = build_bundles(tools, samples, mold)
    for rule, group in checks.items():
        for check in group:
            try:
                before_valid[rule].append(validate(check, mold, findings))
            except ValueError as error:
                before_why[check["id"]] = str(error)
            try:
                template = to_template(check, bundles, mold, tools)
                made = make_check(template, bundles=bundles, mold=mold, tools=tools, samples=samples, about=rule)
                after_valid[rule].append(validate(made, mold, findings) | {"id": check["id"]})
            except (Unconvertible, BundleError, ValueError) as error:
                after_why[check["id"]] = f"{type(error).__name__}: {error}"
    return dict(label=label, order=order, mold=mold, findings=findings, checks=checks, bundles=bundles,
                before=summary(mold, findings, checks, before_valid), after=summary(mold, findings, checks, after_valid),
                before_valid=before_valid, after_valid=after_valid, before_why=before_why, after_why=after_why)


def show(r: dict) -> dict:
    total = sum(len(g) for g in r["checks"].values())
    cut = lambda side: sorted(rule for rule, s in r[side].items() if s["uncovered"])  # noqa: E731
    out = {"archive": r["label"], "tests": total, "bundles": [b.id for b in r["bundles"].bundles], "refused_joins": r["bundles"].refused,
           "before": {"valid": sum(s["valid"] for s in r["before"].values()), "invalid": len(r["before_why"]), "rules": len(r["mold"]["rules"]),
                      "uncovered_rules": cut("before")},
           "after": {"valid": sum(s["valid"] for s in r["after"].values()), "invalid": len(r["after_why"]), "rules": len(r["mold"]["rules"]),
                     "uncovered_rules": cut("after")},
           "per_rule_after": r["after"], "reasons_after": r["after_why"], "reasons_before": r["before_why"]}
    return out


async def bench(r: dict):
    version = sorted((r["order"] / "versions").glob("*.py"))[-1]
    checks = [c for g in r["after_valid"].values() for c in g if not c.get("builtin")]
    with tempfile.TemporaryDirectory() as folder:
        product = Path(folder)
        shutil.copytree(Path(harness.__file__).parent / "skeleton" / "app", product / "app")
        shutil.copyfile(version, product / "app" / "logic.py")
        gateway = Gateway(None)
        async with gateway.serving(), Bench(product, gateway, r["mold"], r["findings"]["tools"], r["findings"]["samples"], "1.0.0") as bench_:
            results = [await bench_.run(check, way) for check in checks for way in WAYS]
    failed = sorted({x.check_id for x in results if not x.passed})
    return {"version": version.stem, "runs": len(results), "passed": sum(x.passed for x in results), "failed_checks": failed}


async def main(paths, with_bench, out):
    report = []
    for label, root in zip(("M", "N", "O"), paths, strict=True):
        r = run(label, root)
        entry = show(r)
        if with_bench:
            entry["bench_after"] = await bench(r)
        report.append(entry)
        b, a = entry["before"], entry["after"]
        print(f"{label}: {entry['tests']} archived checks | BEFORE valid {b['valid']}, uncovered rules {len(b['uncovered_rules'])} {b['uncovered_rules']}"
              f" | AFTER valid {a['valid']}, uncovered rules {len(a['uncovered_rules'])} {a['uncovered_rules']}", flush=True)
        for name, why in entry["reasons_after"].items():
            print(f"   not valid after: {name}: {why[:200]}", flush=True)
        if with_bench:
            print("   bench:", entry["bench_after"], flush=True)
    if out:
        Path(out).write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs=3, type=Path)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--json")
    args = parser.parse_args()
    asyncio.run(main(args.paths, args.bench, args.json))
