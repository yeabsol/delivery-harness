"""Reproduce the review observations inside the candidate test image.

Mount this file read-only, disable container networking, and set
PYTHONPATH=/app/src:/app/tests:/app/scripts before running it.
Assertions confirm the observed defects.
"""

import asyncio
import io
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import rehearsal_world
from harness.checks import base_records
from harness.discovery import did_reset
from test_pipeline import PAY
from test_rehearsal_m import SAMPLES, looked

pay = {"calls": [{"tool": PAY, "args": {"loan_id": "L-900", "amount": 4000}, "event": 1}]}
delivery = {
    "kind": "message.created",
    "now": "2027-03-01T12:00:00Z",
    "payload": {"message_id": "P-1", "loan_id": "L-900"},
}
explicit = looked(pay.copy(), deliveries=[delivery], world=[
    {"tool": "loans_get", "args": {"loan_id": "L-900"}, "result": {}},
])
implicit = looked(pay.copy(), deliveries=[delivery])
for name, check in [("explicit fixture", explicit), ("automatic fixture", implicit)]:
    result = next(w["result"] for w in check["world"] if w["tool"] == "loans_get")
    print(f"{name}: {result['loan_id']} deposit {result['deposit']}")
assert base_records(SAMPLES)["loans_get"]["result"]["deposit"] == 18000
assert next(w for w in explicit["world"] if w["tool"] == "loans_get")["result"]["deposit"] == 4000
assert next(w for w in implicit["world"] if w["tool"] == "loans_get")["result"]["deposit"] == 18000

for reply in (503, [503], [[503]], {"reset": True, "data": False},
              302, [302], {"reset": True, "data": [302]}):
    print(f"reset reply {reply!r}: {did_reset(reply)}")
assert did_reset(302) is False and did_reset({"reset": True, "data": [302]}) is True


class RecordedShift:
    completed = True
    questions = []

    async def start(self):
        return SimpleNamespace(should_exit=False), asyncio.sleep(0)

    def order(self):
        return {"order_id": "review-order", "run_id": "review-run"}

    async def shift(self, deliver, product_id, webhook):
        return {"payments_right": True, "states_right": 11, "states": 11, "effects_of_repeats": 0,
                "unsigned_replies": ["synthetic-A"], "unanswered": ["synthetic-B"], "slowest_answer_s": 121}

    async def change(self, call, product_id, webhook):
        return {"result": "PASS"}


class RecordedEndpoint:
    def __init__(self, harness, secret):
        pass

    async def data(self, tool, arguments):
        if tool == "submit_order":
            return {"product_id": "review-product"}
        return {"state": "live", "stage": "live", "note": ""}


with patch.object(rehearsal_world, "RehearsalWorld", RecordedShift), patch("simhours_fake.FakeSimHours", RecordedEndpoint):
    with redirect_stdout(io.StringIO()):
        result = asyncio.run(rehearsal_world.play("unused", "unused", 1))
print(f"rehearsal aggregate: {result['result']}, with unsigned={len(result['unsigned_replies'])}, "
      f"unanswered={len(result['unanswered'])}, slowest={result['slowest_answer_s']}s")
assert result["result"] == "PASS"
