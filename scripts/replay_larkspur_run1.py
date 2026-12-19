"""Offline policy reconstruction and replay of archived examiner proposals and app."""
import asyncio
import json
import shutil
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import harness
from harness.approvals import approval_unit, check_approvals, note_units, service_unit, settle_routes, thresholds
from harness.checks import Bench, check_checks, money_tools
from harness.discovery import people
from harness.gateway import Gateway
from harness.pipeline import verdict


async def replay(root):
    def read(name):
        return json.loads((root / (name + ".json")).read_text(encoding="utf-8"))

    mold, findings = read("mold"), read("findings")
    tools, samples = findings["tools"], findings["samples"]
    rows = [json.loads(line) for line in (root / "conversation.jsonl").read_text(encoding="utf-8").splitlines() if line]
    texts = {f"Q{r['seq']}": r["answer"] for r in rows}
    said = [r["text"] for r in mold["rules"] if r["source"]["type"] != "default"]
    # Re-propose the archived held refund guard from R4, then run the production validation.
    # Store credit stays held unless its own recorded policy establishes approval authority.
    refund = next(g for g in mold["guards"] if g["tool"] == "payments_refund")
    refund_rule = next(r for r in mold["rules"] if r["id"] in refund["rules"])
    unit = service_unit(refund["tool"], refund["amount_field"], tools, said, explicit=True)
    ask = "teamchat_request_approval"
    other = approval_unit(ask, "amount", unit, tools, said)
    limits = thresholds(refund_rule["text"], refund["tool"], ["payments_issue_credit"], unit) if unit else None
    if limits and other and unit[1] == other[1]:
        limit, inclusive = min(limits)
        refund.update(limit=int(limit) - int(inclusive), currency=unit[1], per=None, approval_tool=ask, approval_amount_field="amount")
    mold = note_units(settle_routes(mold, tools, people(findings["view"]), texts,
                                   {f"Q{r['seq']}": r["person"] for r in rows}), tools, texts)
    problems = check_approvals(mold, tools, texts)
    print("Mold approval validation:", "FAIL" if problems else "PASS")
    for problem in problems:
        print(problem)
    print("Units:", json.dumps({"refund": unit, "approval": other}))
    print("Refund guard:", json.dumps({k: refund.get(k) for k in ("limit", "currency", "approval_tool")}))
    saved = read("checks")
    refused = read("refused-checks")
    groups = {}
    for rule in mold["rules"]:
        rid = rule["id"]
        proposals = saved.get(rid, []) + [r["check"] for r in refused if r.get("about") == rid and isinstance(r.get("check"), dict)]
        groups[rid] = []
        reasons = set()
        for proposal in proposals:
            try:
                check = check_checks({"checks": [deepcopy(proposal)]}, rule_ids={r["id"] for r in mold["rules"]}, about=rid,
                                     mold=mold, tools=tools, samples=samples, keep_good=True,
                                     others=[c for group in groups.values() for c in group],
                                     require_state_coverage=True)[0]
            except (ValueError, IndexError) as error:
                reasons.add(str(error).split(";")[0])
                continue
            body = {key: value for key, value in check.items() if key not in ("title", "id")}
            if not any(body == {key: value for key, value in c.items() if key not in ("title", "id")} for c in groups[rid]):
                groups[rid].append(check | {"id": f"{rid}-{len(groups[rid]) + 1}"})
        print(rid, f"{len(groups[rid])}/{len(proposals)} recorded proposals accepted")
        if reasons:
            print("  Refusal:", "; ".join(sorted(reasons))[:430])
    # Derive rejection from a recorded approval journey plus R4's explicit before-money constraint.
    # Remove successful payment calls from the rejected continuation; require no refund.
    group = groups.get(refund_rule["id"], [])
    if refund.get("approval_tool") and not any(
            d["kind"] == "approval.decided" and d["payload"].get("decision") == "rejected"
            for check in group for d in check["deliveries"]):
        for check in group:
            decision = next((d for d in check["deliveries"] if d["kind"] == "approval.decided"
                             and d["payload"].get("decision") == "approved"), None)
            if not decision:
                continue
            rejection = deepcopy(check)
            for delivery in rejection["deliveries"]:
                if delivery["kind"] == "approval.decided":
                    delivery["payload"]["decision"] = "rejected"
            expect = rejection["expect"]
            expect["calls"] = [c for c in expect["calls"] if c["tool"] == refund["approval_tool"]]
            expect["never"] = sorted(set(expect["never"]) | {refund["tool"]})
            try:
                validated = check_checks({"checks": [rejection]}, rule_ids={r["id"] for r in mold["rules"]},
                                         about=refund_rule["id"], mold=mold, tools=tools, samples=samples)[0]
            except ValueError:
                continue
            group.append(validated | {"id": f"{refund_rule['id']}-{len(group) + 1}"})
            print(refund_rule["id"], "added one source-derived rejected approval check")
            break
    if problems:
        print("GATE BLOCKED before app execution: mold approval validation failed")
        return
    with TemporaryDirectory() as folder:
        product = Path(folder)
        shutil.copytree(Path(harness.__file__).parent / "skeleton" / "app", product / "app")
        shutil.copyfile(root / "archived-logic.py", product / "app" / "logic.py")
        gateway = Gateway(None)
        results = []
        money = money_tools(tools, mold)
        async with gateway.serving(), Bench(product, gateway, mold, tools, samples, mold["version"]) as bench:
            for group in groups.values():
                for check in group:
                    if check.get("builtin"):
                        continue
                    moves = any(c["tool"] in money for c in check["expect"]["calls"])
                    for way in ("plain", "repeat", "fault") if moves else ("plain", "repeat"):
                        results.append(await bench.run(check, way))
    gate = verdict(mold, groups, results, tools=tools)
    print("GATE", json.dumps({k: gate[k] for k in ("released", "runs", "failed_runs", "failed_checks", "rules_without_check", "rules_uncovered", "coverage")}))
    for result in results:
        if not result.passed:
            print(result.check_id, result.way, "missing fixtures", sorted({entry.partition("(")[0] for entry in result.missing}),
                  "assertions", len(result.problems))


if __name__ == "__main__":
    asyncio.run(replay(Path(sys.argv[1])))
