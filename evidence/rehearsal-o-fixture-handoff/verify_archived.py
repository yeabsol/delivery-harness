"""Offline validation and final-version bench replay of archived M, N and O inputs."""

import argparse
import asyncio
import json
import shutil
import tempfile
from copy import deepcopy
from pathlib import Path

import harness
from harness.approvals import note_units, settle_routes
from harness.checks import WAYS, Bench, check_checks
from harness.gateway import Gateway
from harness.mold import preserve_transitions


def archive(root, label):
    order = root / "order"
    mold, findings, checks = [json.loads((order / f"{n}.json").read_text(encoding="utf-8"))
                              for n in ("mold", "findings", "checks")]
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
    return check_checks({"checks": [deepcopy(check)]}, rule_ids={r["id"] for r in mold["rules"]},
                        about=check["rules"][0], mold=mold, tools=findings["tools"], samples=findings["samples"])[0]


def diagnose(label, checks, mold, findings):
    kept, rejected = [], {}
    indexed = {c["id"]: c for group in checks.values() for c in group}
    for name, check in indexed.items():
        try:
            kept.append(validate(check, mold, findings))
        except ValueError as error:
            rejected[name] = str(error)
    print(f"{label}: {len(kept)} accepted, {len(rejected)} rejected", flush=True)
    for name, reason in rejected.items():
        print(f"  {name}: {reason[:230]}", flush=True)

    if label == "M":
        assert {"R_TIMELY_RETURN-1", "R_TIMELY_RETURN-2", "R_TIMELY_RETURN-3"} <= rejected.keys()
        assert all("different record than its lookup" in rejected[f"R_TIMELY_RETURN-{i}"] for i in range(1, 4))
    if label == "N":
        assert any("when everything is done, set the message to solved" in r["text"].lower() for r in mold["rules"])
        assert "cited rules do not forbid desk_set_status" in rejected["R_ZERO_OR_NEGATIVE-2"]
        assert "needs a positive amount" in rejected["R_APPROVAL_REJECTED-1"]
    if label == "O":
        for name in ("R6-1", "R8-3", "R9-1", "R9-3"):
            assert any(token in rejected[name] for token in ("sender owns", "reading names", "disagree about the business record"))
        for partial in (False, True):
            check = deepcopy(indexed["R9-3"])
            if partial:
                item = next(w for w in check["world"] if w["tool"] == "desk_get_message")
                item["result"] = {"message_id": item["args"]["message_id"], "text": "I returned the saw, loan L-903."}
            else:
                check["world"] = [w for w in check["world"] if w["tool"] != "desk_get_message"]
            try:
                validate(check, mold, findings)
            except ValueError as error:
                expected = "message is missing" if partial else "event record has no matching discovery result"
                assert expected in str(error), str(error)
                print(f"  R9-3 {'partial' if partial else 'omitted'} message: rejected as expected", flush=True)
            else:
                raise AssertionError("An ungrounded R9-3 variant passed")
    return [c for c in kept if not c.get("builtin")]


async def replay(order, label, mold, findings, checks):
    version = sorted((order / "versions").glob("*.py"))[-1]
    with tempfile.TemporaryDirectory() as folder:
        product = Path(folder)
        shutil.copytree(Path(harness.__file__).parent / "skeleton" / "app", product / "app")
        shutil.copyfile(version, product / "app" / "logic.py")
        gateway = Gateway(None)
        async with gateway.serving(), Bench(product, gateway, mold, findings["tools"], findings["samples"], "1.0.0") as bench:
            results = [await bench.run(check, way) for check in checks for way in WAYS]
    failed = sorted({r.check_id for r in results if not r.passed})
    passed = sum(r.passed for r in results)
    print(f"{label}: {version.stem} passed {passed}/{len(results)} bench runs on the accepted subset", flush=True)
    if failed:
        print(f"  failed check ids: {', '.join(failed)}", flush=True)


async def main(paths, run_bench):
    for label, root in zip(("M", "N", "O"), paths, strict=True):
        order, mold, findings, checks = archive(root, label)
        kept = diagnose(label, checks, mold, findings)
        if run_bench:
            await replay(order, label, mold, findings, kept)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs=3, type=Path)
    parser.add_argument("--bench", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.paths, args.bench))
