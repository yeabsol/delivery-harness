"""The five blockers that the review of 5f1d853 confirmed, tried on whatever code is in /app/src. Offline, no model call.
docker run --rm -i --network none <image> python - < evidence/friday-preparation/review_blockers_5f1d853.py"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path
sys.path[:0] = ["/app/src", "/app/tests"]
from test_pipeline import ASK, GOOD, MOLD, PAY, STATUS, TOOLS, Services, decided, fresh, rule, situation  # noqa: E402
from harness.checks import Bench, check_checks  # noqa: E402
from harness.discovery import reply_text  # noqa: E402
from harness.gateway import Gateway, Instance, NotNow  # noqa: E402
from harness.mold import check_mold  # noqa: E402
from harness.pipeline import SKELETON  # noqa: E402
from harness.store import Store  # noqa: E402

L = json.load(open("/app/tests/fixtures/rehearsal_l.json"))


def say(name, fixed):
    print(f"{name}: {'FIXED' if fixed else 'DEFECT PRESENT'}")


def refused(work):
    try:
        work()
    except ValueError:
        return True
    return False


def policy(text, limit, **more):
    mold = fresh(MOLD)
    mold["rules"][1] = rule("R2", text, "money")
    mold["guards"][0] |= {"limit": limit, "rules": ["R2"]}
    return refused(lambda: check_mold(mold | more, TOOLS, 1, set()))


say("1a a limit a hundred times too high (cents taken for dollars) is refused", policy("Refunds above 12000 cents need approval.", 1200000))
say("1b a limit without a unit is refused", policy("Refunds above 12000 need approval.", 12000))
say("1c a number of days is no approval limit", policy("After 30 days, refunds above 12000 cents need approval.", 30))
say("1d a rule about credits does not protect refunds", policy("Credits above 12000 cents need approval.", 12000))
say("1e a policy without the usual words still needs a decision", policy("Refunds above 12000 cents are only made after Ana has seen them.", 0, guards=[]))


def pay(answer):
    with tempfile.TemporaryDirectory() as folder:
        store, services, keys = Store(Path(folder) / "s" / "a.sqlite3"), Services(), []

        async def act(tool, arguments, key):
            keys.append(key)
            return answer
        services.act = act
        instance = Instance("p", "1", services, [], store, "run")
        for _ in range(2):
            try:
                asyncio.run(Gateway(None).perform(instance, "act", {"tool": PAY, "once": "x", "arguments": {"loan_id": "L", "amount": 100}}, "rq"))
            except NotNow:
                pass
        state = store.one("SELECT state FROM business_actions")["state"]
        store.close()
        return state == "started" and keys == [f"p/{PAY}/x"] * 2
say("2a a pending payment stays open and keeps its key", pay({"refund_id": "r", "status": "pending"}))
say("2b an unrecognised answer stays open and keeps its key", pay({"status": "banana"}))
say("2c a completed order does not prove the payment", pay({"order_id": "o-1", "status": "completed"}))
say("2d 'Request received' does not prove the payment", pay({"ok": True, "message": "Request received"}))
say("2e a ticket id with the amount does not prove the payment", pay({"ticket_id": "t-9", "amount": 100}))


def look(check, about, mold=L["mold"], tools=L["tools"], samples=L["samples"]):
    return check_checks({"checks": [fresh(check)]}, rule_ids={r["id"] for r in mold["rules"]}, about=about, mold=mold, tools=tools, samples=samples)
say("3 R9-1 as it was saved is refused", refused(lambda: look(next(c for g in L["checks"].values() for c in g if c.get("id") == "R9-1"), "R9")))

mold = fresh(MOLD)
mold["rules"][1]["text"] += " If the approval is rejected, set it to with_staff, then to solved."
case = situation("x", ["R2"], {"deposit": 20000}, [(ASK, {"amount": 20000}), (PAY, {"amount": 20000}), (STATUS, {"message_id": "m1", "status": "with_staff"}),
                                                    (STATUS, {"message_id": "m1", "status": "solved"})], more=[decided("approved")])
case["expect"]["calls"][2]["demanded_by"] = "set it to with_staff, then to solved"
say("4a a rule about a rejection proves nothing after an approval", refused(lambda: look(case, "R2", mold, TOOLS, [])))


async def overwritten():
    with tempfile.TemporaryDirectory() as folder:
        app = Path(folder) / "app"
        app.mkdir()
        for name in ("__init__.py", "kit.py", "server.py"):
            (app / name).write_text((SKELETON / "app" / name).read_text())
        line = '        return finish(ctx, message_id, "with_staff", "", "R3")'
        (app / "logic.py").write_text(GOOD.replace(line, f'        finish(ctx, message_id, "with_staff", "", "R3")\n{line.replace("with_staff", "solved")}'))
        check = look(situation("damaged", ["R3"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY]), "R3", MOLD, TOOLS, [])[0] | {"id": "R3-1"}
        gateway = Gateway(None)
        async with gateway.serving(), Bench(Path(folder), gateway, MOLD, TOOLS, [], "1.0.0") as bench:
            return not (await bench.run(check, "plain")).passed
say("4b a right state that a later action overwrites fails", asyncio.run(overwritten()))
say("5 an explicit service error is no answer", all(reply_text(r) is None for r in (
    {"status": "error", "message": "The assistant is busy"}, {"code": "timeout", "message": "Try again"}, "503 Service Unavailable", "Error: timed out")))
