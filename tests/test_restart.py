"""Restarts, including a killed process."""

import asyncio
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from support import (
    FakeSimHours, RecordingApp, free_port, make_live, make_secret, new_delivery, new_order, running, wait_http,
)

SRC = str(Path(__file__).parent.parent / "src")


@pytest.mark.skipif(os.name == "nt", reason="uses SIGKILL")
def test_orders_and_answers_survive_a_killed_process(tmp_path):
    secret, port, logs = make_secret(), free_port(), []
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": SRC, "PORT": str(port), "SIMHOURS_WORKDIR": str(tmp_path),
           "HARNESS_REGISTRATION_SECRET": secret}
    sim, order = FakeSimHours(f"http://127.0.0.1:{port}/mcp", secret), new_order()

    async def session():
        process = subprocess.Popen([sys.executable, "-m", "harness"], env=env, stderr=subprocess.PIPE, text=True)
        try:
            await wait_http(f"http://127.0.0.1:{port}/healthz")
            answer = await sim.data("submit_order", order)
            return answer, await sim.data("deliver", new_delivery(answer["product_id"], "req-1"))
        finally:
            process.send_signal(signal.SIGKILL)
            logs.append(process.communicate()[1])

    first, second = asyncio.run(session()), asyncio.run(session())
    assert first == second
    text = "".join(logs)
    assert "accepted for product" in text  # the log was really captured
    assert "token-synthetic" not in text and secret not in text


def test_an_interrupted_delivery_is_finished_after_restart(tmp_path):
    stuck, healthy = RecordingApp(delay=60), RecordingApp()

    async def go():
        async with running(tmp_path, dispatcher=stuck, deadline=1.0) as r:
            order = new_order()
            product = (await r.sim.data("submit_order", order))["product_id"]
            make_live(r.harness.store, order["order_id"])
            request = new_delivery(product)
            first = await r.sim.data("deliver", request)
            secret = r.secret
        async with running(tmp_path, secret, dispatcher=healthy) as r:
            for _ in range(50):
                row = r.harness.store.delivery(product, request["request_id"])
                if row["state"] == "done":
                    break
                await asyncio.sleep(0.1)
            return first, row, await r.sim.data("deliver", request)
    first, row, repeated = asyncio.run(go())
    assert first["status"] == "deferred" and repeated == first
    assert json.loads(row["outcome_json"])["status"] == "handled" and len(healthy.seen) == 1


class Build:
    def __init__(self, seconds):
        self.seconds, self.started, self.finished = seconds, 0, 0

    async def process(self, order_id):
        self.started += 1
        await asyncio.sleep(self.seconds)
        self.finished += 1


def test_an_interrupted_order_is_picked_up_again(tmp_path):
    slow, quick = Build(60), Build(0)

    async def go():
        async with running(tmp_path, processor=slow) as r:
            await r.sim.data("submit_order", new_order())
            await asyncio.sleep(0.5)
        async with running(tmp_path, processor=quick) as r:
            await asyncio.sleep(0.5)
            return r.harness.store.one("SELECT state FROM pending_work WHERE kind='order'")["state"]
    assert asyncio.run(go()) == "done"
    assert (slow.started, slow.finished, quick.started, quick.finished) == (1, 0, 1, 1)
