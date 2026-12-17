"""The six defects that the review of 2598bf8 confirmed, tried on whatever code is in /app/src. Offline, no model call.
docker run --rm -i --network none trp2-harness:test python - < evidence/friday-preparation/review_defects.py"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path
sys.path[:0] = ["/app/src", "/app/tests"]
from harness.checks import check_checks, conflict, money_tools  # noqa: E402
from harness.discovery import Discovery, Findings, unanswered  # noqa: E402
from harness.mold import check_mold  # noqa: E402
from harness.routing import For  # noqa: E402
from harness.store import Store  # noqa: E402
from harness.world import DEFAULT_TRANSIENT, _opened  # noqa: E402

L = json.load(open("/app/tests/fixtures/rehearsal_l.json"))
MOLD, TOOLS = L["mold"], L["tools"]
CASES = {c["id"]: c for g in L["checks"].values() for c in g if not c.get("builtin")}


def copy(value):
    return json.loads(json.dumps(value))


def refused(work):
    try:
        work()
    except Exception as error:
        return type(error).__name__
    return None


def look(check, tools=TOOLS):
    return check_checks({"checks": [copy(check)]}, rule_ids={r["id"] for r in MOLD["rules"]}, about=check["rules"][0], mold=MOLD, tools=tools,
                        samples=L["samples"])


def say(name, fixed):
    print(f"{name}: {'FIXED' if fixed else 'DEFECT PRESENT'}")


bare = copy(MOLD) | {"guards": []}
for rule in bare["rules"]:
    rule["source"] = {"type": "default", "ref": "", "reason": "careful"}
bare.update(success=[], decisions=[])
say("1 an approval rule without a guard is refused", refused(lambda: check_mold(bare, TOOLS, 99, set())))
empty = {"ok": True, "data": {"status": "ok", "response": None}, "error": None}
inner = {"ok": True, "data": {"status": "ok", "response": {"ok": False, "error": {"code": "out_of_stock"}}}, "error": None}
effect = ("service",) if "Effect" in dir(sys.modules["harness.world"]) else ()
say("2 an empty answer and an inner error are not a success", all(refused(lambda a=a: _opened(a, DEFAULT_TRANSIENT, *effect)) for a in (empty, inner)))


async def status_mismatch():
    from test_pipeline import GOOD, MOLD as M, PAY, STATUS, TOOLS as T, situation
    from harness.checks import Bench
    from harness.gateway import Gateway
    from harness.pipeline import SKELETON
    with tempfile.TemporaryDirectory() as folder:
        app = Path(folder) / "app"
        app.mkdir()
        for name in ("__init__.py", "kit.py", "server.py"):
            (app / name).write_text((SKELETON / "app" / name).read_text())
        (app / "logic.py").write_text(GOOD)
        check = situation("damaged", ["R3"], {"damaged": True}, [(STATUS, {"status": "with_staff"})], [PAY]) | {"id": "R3-1"}
        check["expect"]["status"] = "deferred"
        gateway = Gateway(None)
        async with gateway.serving(), Bench(Path(folder), gateway, M, T, [], "1.0.0") as bench:
            return await bench.run(check, "plain")
result = asyncio.run(status_mismatch())
say("3 a wrong answer status fails the check, privately", not result.passed and "deferred" not in str(result.problems))

one = look(CASES["R4-2"])[0]
two = copy(one)
two["deliveries"][0]["now"] = two["deliveries"][0]["now"][:11] + "03:04:05+00:00"
two["expect"]["calls"][0]["args"]["amount"] = 1
say("4a two times of one day are two situations", conflict(one, two, MOLD, money_tools(TOOLS, MOLD)) is None)
vague = copy(CASES["R8-1"])
vague["expect"]["calls"][1]["demanded_by"] = "set the message to with_staff and call the member"
say("4b a citation without the sequence is not enough", refused(lambda: look(vague)))
unseen = copy(CASES["R4-2"])
next(w for w in unseen["world"] if w["tool"] == "desk_get_message")["result"]["status"] = "archived"
say("4c a state that no sample shows is not invalid", not refused(lambda: look(unseen)))


class Client:
    def __init__(self, reply=None):
        self.reply, self.asked = reply, 0

    async def call(self, tool, arguments):
        self.asked += 1
        if self.reply == "crash":
            raise KeyboardInterrupt
        return self.reply


def discovery(folder, client):
    store = Store(Path(folder) / "s" / "a.sqlite3")
    return store, Discovery(store, None, client, {"order_id": "o", "run_id": "r", "product_id": "p", "client_name": "c", "request_text": "t"},
                            For(), Findings(), lambda _: None)


with tempfile.TemporaryDirectory() as folder:
    store, talk = discovery(folder, Client({"answer": ""}))
    asyncio.run(talk._ask("ann", "Which days?", ""))
    say("5 a blank reply is unanswered", unanswered(store.conversation("o")[0]))
with tempfile.TemporaryDirectory() as folder:
    store, talk = discovery(folder, Client("crash"))
    try:
        asyncio.run(talk._ask("ann", "Which days?", ""))
    except KeyboardInterrupt:
        pass
    store.close()
    store, talk = discovery(folder, client := Client({"answer": "Ten."}))
    asyncio.run(talk._ask("ann", "Which days?", ""))
    say("6 a question that was on its way at a crash is not sent again", client.asked == 0)
