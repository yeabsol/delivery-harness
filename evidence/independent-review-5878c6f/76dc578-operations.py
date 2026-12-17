"""Offline quota, discovery, and practice-reset probes for 76dc578.

Run with PYTHONPATH=/app/src:/app/tests:/app/scripts in the candidate's test image.
The model and MCP transports are synthetic. All SQLite files are temporary.
"""

import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx2
from pytest import MonkeyPatch
from test_pipeline import store_in
from test_review_5878c6f import Client, discover, tool

from harness import routing
from harness.config import Settings
from harness.discovery import Findings, service_error
from harness.models import ModelAnswer
from harness.pipeline import Folder
from harness.store import RunStopped
from harness.world import RetryPolicy, WorldClient, WorldUnavailable


async def quota(path):
    from rehearse import spare_flash

    spare_flash(4)
    model = "gemini:gemini-3.6-flash"
    settings = Settings(gemini_api_key="synthetic")
    routers = [
        routing.Router(settings, store_in(path), routes={"plan": (model,)})
        for _ in range(2)
    ]
    sends = []

    async def answer(provider, name, prompt, **options):
        sends.append(prompt)
        await asyncio.sleep(0.05)
        return ModelAnswer("ok", provider.name, name, name, 1, 1, 50, {}, cost_usd=0)

    with patch.object(routing, "ask", answer):
        results = await asyncio.gather(
            *(routers[n % 2].complete("plan", f"probe {n}") for n in range(12)),
            return_exceptions=True,
        )
        assert len(sends) == 4 and sum(isinstance(r, routing.NoModel) for r in results) == 8
        replacement = routing.Router(settings, store_in(path), routes={"plan": (model,)})
        try:
            await replacement.complete("plan", "after reopening SQLite")
        except routing.NoModel:
            print("PASS Flash: 4/12 requests sent across two SQLite connections; reopening cannot send a fifth.")
        else:
            raise AssertionError("Flash quota was lost on reopening")


def resumed_discovery(path):
    with MonkeyPatch.context() as monkeypatch:
        client = Client({})
        first = discover(path, client, monkeypatch)
        folder = Folder(path / "orders", "o")
        folder.write("findings", asdict(Findings(finished=True)))
        first.store.stop_run("r", "synthetic operator stop")
        restarted = discover(path, client, monkeypatch)
        try:
            restarted()
        except RunStopped:
            assert client.calls == [] and not folder.read("findings")["complete"]
        else:
            raise AssertionError("stopped discovery ran after reopening")
        restarted.store.resume_run("r")
        assert discover(path, client, monkeypatch)().complete
        assert client.calls[-1] == "practice_reset"
        print("PASS discovery: persisted stop blocked all calls on restart; resume sampled and reset.")


async def stop_during_handshake(path):
    store = store_in(path)
    methods = []

    async def handle(request):
        message = json.loads(await request.aread())
        method = message["method"]
        methods.append(method)
        if method == "server/discover":
            return httpx2.Response(200, json={
                "jsonrpc": "2.0", "id": message["id"],
                "error": {"code": -32601, "message": "Method not found"},
            })
        if method == "initialize":
            return httpx2.Response(200, json={
                "jsonrpc": "2.0", "id": message["id"], "result": {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "synthetic", "version": "1"},
                },
            })
        if method == "notifications/initialized":
            store.stop_run("r", "stop during MCP initialization")
            return httpx2.Response(202)
        if method == "tools/call":
            assert store.stopped("r"), "stop must precede tool dispatch"
            return httpx2.Response(200, json={
                "jsonrpc": "2.0", "id": message["id"], "result": {
                    "content": [], "structuredContent": {"reset": True},
                },
            })
        raise AssertionError(method)

    client = WorldClient(
        "http://127.0.0.1:1/mcp", "synthetic", "factory",
        transport=httpx2.MockTransport(handle), retry=RetryPolicy(attempts=1),
        stopped=lambda: store.stopped("r"),
    )
    client._schemas = {"practice_reset": tool()}
    try:
        await client.call("practice_reset")
    except RunStopped:
        assert "tools/call" not in methods
        print("PASS stop during MCP initialization: no tool dispatch.")
    else:
        assert "tools/call" in methods
        print("FAIL stop during MCP initialization: practice_reset dispatched after the stop.")


def reset(path, answer):
    with MonkeyPatch.context() as monkeypatch:
        client = Client({"practice_reset": answer})
        try:
            complete = discover(path, client, monkeypatch)().complete
        except WorldUnavailable:
            assert not Folder(path / "orders", "o").read("findings")["complete"]
            client.answers = {}
            assert discover(path, client, monkeypatch)().complete
            print(f"PASS reset: {answer!r} held discovery open and a successful retry completed it.")
        else:
            assert complete
            print(f"FAIL reset: {answer!r} marked discovery complete.")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        path = Path(directory)
        asyncio.run(quota(path / "quota"))
        resumed_discovery(path / "restart")
        asyncio.run(stop_during_handshake(path / "handshake"))
        reset(path / "http-error", {"http_status": 503, "retryable": True})
        reset(path / "false-result", {"reset": True, "result": False})
        outage = {"status": "error", "message": "Backend unavailable", "trace_id": "synthetic"}
        assert service_error(outage)
        print("PASS discovery sample: adding a trace ID no longer masks the outage.")
