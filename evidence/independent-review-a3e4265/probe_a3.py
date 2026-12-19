"""Independent probes of a3e4265 (Claude Code). Offline, no models, no network.

Run inside the candidate test image with PYTHONPATH=/app/src:/app/tests:/app/scripts.
Prints one line per probe: PASS when the behaviour is right, FINDING when it is not.
"""

import asyncio
import json

import rehearsal_world
from harness.checks import base_for, base_records, check_checks
from harness.discovery import did_reset
from rehearsal_world import DeliveryTraffic, RehearsalWorld
from test_pipeline import MOLD, PAY, TOOLS, fresh
from test_rehearsal_m import L900, L901, MESSAGE, RULES, SAMPLES

out = []


def report(name, ok, detail):
    out.append(f"{'PASS   ' if ok else 'FINDING'} {name}: {detail}")


def looked_with(samples, payload, world=None, tools=TOOLS):
    pay = {"calls": [{"tool": PAY, "args": {"loan_id": "L-900", "amount": 4000}, "event": 1}]}
    check = {"title": "t", "rules": ["R1"], "reading": {"injury": False, "loan_id": "L-900"}, "world": world or [], "expect": pay,
             "deliveries": [{"kind": "message.created", "now": "2027-03-01T12:00:00Z", "payload": payload}]}
    mold = fresh(MOLD) | {"rules": fresh(RULES)}
    found = check_checks({"checks": [check]}, rule_ids={r["id"] for r in mold["rules"]}, about="R1", mold=mold, tools=tools, samples=samples)
    return found


def loans(check):
    return [(w["args"], w["result"].get("deposit") if isinstance(w["result"], dict) else w["result"]) for w in check["world"] if w["tool"] == "loans_get"]


# ---- T1: examiner fixtures --------------------------------------------------------------------------------------------------
c = looked_with(SAMPLES, {"message_id": "P-1", "loan_id": "L-900"})[0]
report("T1a automatic fixture, record sampled under the same arguments (Codex's probe)", loans(c) == [({"loan_id": "L-900"}, 4000)], loans(c))

c = looked_with(SAMPLES, {"message_id": "P-1", "loan_id": "l-900 "})[0]
report("T1b payload value differs only in case/space from the sampled arguments", all(d == 4000 for _, d in loans(c)), loans(c))

extra = [{"tool": "loans_get", "arguments": {"loan_id": "L-900", "include": "all"}, "result": L900}, *SAMPLES[1:]]
item = {"tool": "loans_get", "args": {"loan_id": "L-900"}}
got = base_for(item, extra, base_records(extra))
report("T1c record sampled with an extra optional argument", got and got.get("deposit") == 4000, got and got.get("deposit"))

# The record was seen in discovery, but through another tool (a list answer), not through loans_get.
found_tool = {"tool": "loans_find", "arguments": {"member_email": "ana@example.test"}, "result": [L900]}
seen_elsewhere = [found_tool, SAMPLES[1], SAMPLES[2]]
got = base_for(item, seen_elsewhere, base_records(seen_elsewhere))
report("T1d record seen in discovery only through another tool's answer", got and got.get("deposit") == 4000,
       f"loans_get L-900 gets deposit {got and got.get('deposit')}, member {got and got.get('member_email')}")

got = base_for({"tool": "loans_get", "args": {"loan_id": "L-77"}}, SAMPLES, base_records(SAMPLES))
report("T1e record that nobody saw (template under its own number)", False,
       f"L-77 gets deposit {got['deposit']} and member {got['member_email']} from L-901 (known limitation, Codex lists it)")

# ---- T3: practice reset -------------------------------------------------------------------------------------------------------
expect = {
    # explicit successes that a service may plausibly send
    json.dumps({"reset": True}): True,
    json.dumps({"status": "success", "code": 0}): True,
    json.dumps({"status": "ok", "code": 0}): True,
    json.dumps({"result": "success", "code": 0}): True,
    json.dumps({"ok": True, "statusCode": 0}): True,
    json.dumps({"status": "reset", "code": 0}): True,
    json.dumps({"reset": True, "records_cleared": 12}): True,
    json.dumps({"reset": True, "restored": 40}): True,
    # failures
    json.dumps(302): False, json.dumps([302]): False, json.dumps({"reset": True, "data": [302]}): False,
    json.dumps("302"): False, json.dumps({"reset": True, "status": 302}): False, json.dumps({"reset": True, "data": {"status": [302]}}): False,
    json.dumps("302 Found"): False, json.dumps({"reset": True, "data": "HTTP 302 redirect"}): False,
    json.dumps({"code": 0}): False,
}
for text, want in expect.items():
    got = did_reset(json.loads(text))
    report(f"T3 reset {text}", got is want, f"did_reset={got}, expected {want}")

# ---- T2: rehearsal verdict ----------------------------------------------------------------------------------------------------


async def no_wait(_):
    pass


rehearsal_world.asyncio.sleep = no_wait  # only in this probe process


def shift_with(reply_text, *, status="handled", answer_extra=None, retry_changes=None):
    world = RehearsalWorld()
    world.completed = {"version": "1.0.0"}
    for case in ("M-1", "M-2"):
        world.live.messages[case]["replies"].append(reply_text)
    seen = {}

    def judge(repeated):
        return world.reply_report(("M-1", "M-2"), staff=()) | {"payments_right": True, "states_right": 11, "states": 11, "effects_of_repeats": repeated}

    async def deliver(request):
        key = request["request_id"]
        answer = {"request_id": key, "served_by_version": "1.0.0", "status": status, "summary": "first"} | (answer_extra or {})
        if key in seen and retry_changes:
            answer |= retry_changes
        seen[key] = True
        return answer

    world.judge = judge
    return asyncio.run(world.shift(deliver, "product"))


r = shift_with("D1: your whole deposit is back. Juniper Desk.")
report("T2a reply signed 'Juniper Desk.' (trailing full stop) counts as signed", not r["unsigned_replies"], f"unsigned={r['unsigned_replies']}, result={r['result']}")
r = shift_with("D1: your whole deposit is back.\n— Juniper Desk")
report("T2b reply signed '— Juniper Desk' counts as signed", not r["unsigned_replies"], f"unsigned={r['unsigned_replies']}, result={r['result']}")
r = shift_with("Juniper Desk: D1 applies, the deposit is back.")
report("T2c name at the start but not as a signature is unsigned", bool(r["unsigned_replies"]), f"unsigned={r['unsigned_replies']}")
r = shift_with("D1 applies. Juniper Desk", status="rejected")
report("T2d status 'rejected' (official contract value) on every delivery fails the verdict", r["result"] == "FAIL", r["result"])
r = shift_with("D1 applies. Juniper Desk", retry_changes={"served_by_version": "1.1.0"})
report("T2e a same-id retry with another version fails", r["result"] == "FAIL" and r["retry_mismatches"], r["retry_mismatches"])


async def slow():
    calls = 0

    async def deliver(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05 if calls == 1 else 0)
        return {"request_id": request["request_id"], "served_by_version": "1.0.0", "status": "handled", "summary": "x"}

    t = DeliveryTraffic(deliver, "p", "2027-04-08T09:00:00+00:00", 7, deadline_s=0.02)
    await t.send("message.created", {"message_id": "M-1"}, "M-1")
    await t.retry("M-1")
    return t.report()

import asyncio as _a
rehearsal_world.asyncio.sleep = _a.sleep.__wrapped__ if hasattr(_a.sleep, "__wrapped__") else __import__("asyncio").tasks.sleep
r = asyncio.run(slow())
report("T2f a late first delivery makes the contract fail", not r["delivery_contract"] and r["late_deliveries"] == ["M-1"], f"late={r['late_deliveries']}")

print("\n".join(out))
