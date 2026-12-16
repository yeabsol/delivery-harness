"""A local stand-in for Sim Hours. It is NOT the official contract check.

It signs calls the way the lead tutor described and calls all four tools, repeating one
order, one delivery and one event. Payloads are synthetic and invented for this file.

    python scripts/simhours_fake.py https://<front door>/mcp        (secret in HARNESS_REGISTRATION_SECRET)
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from standardwebhooks.webhooks import Webhook


def signed_headers(secret: str, body: bytes, *, webhook_id: str | None = None, at: float | None = None) -> dict[str, str]:
    webhook_id = webhook_id or f"msg_{uuid.uuid4().hex}"
    stamp = int(time.time() if at is None else at)
    signature = Webhook(secret).sign(webhook_id, datetime.fromtimestamp(stamp, tz=timezone.utc), body)
    return {"webhook-id": webhook_id, "webhook-timestamp": str(stamp), "webhook-signature": signature}


class SigningAuth(httpx2.Auth):
    """Signs every HTTP request, each with its own webhook-id."""

    requires_request_body = True

    def __init__(self, secret: str):
        self.secret = secret

    def auth_flow(self, request):
        request.headers.update(signed_headers(self.secret, request.content))
        yield request


class FakeSimHours:
    def __init__(self, url: str, secret: str):
        self.url, self.secret = url, secret

    async def call(self, tool: str, arguments: dict | None = None):
        async with httpx2.AsyncClient(auth=SigningAuth(self.secret), timeout=130) as http:
            async with Client(streamable_http_client(self.url, http_client=http)) as client:
                return await client.call_tool(tool, arguments or {})

    async def data(self, tool: str, arguments: dict | None = None) -> dict:
        """Like Sim Hours, a call that the door did not accept is sent again with a new timestamp."""
        for attempt in range(6):
            try:
                result = await self.call(tool, arguments)
                break
            except Exception:
                if attempt == 5:
                    raise
                await asyncio.sleep(0.5)
        if result.is_error:
            raise RuntimeError(result.content[0].text)
        return result.structured_content

    async def signed_call(self, tool: str, arguments: dict, webhook_id: str) -> dict:
        """One tool call under a chosen webhook-id, the way Sim Hours sends a retry."""
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments}}).encode()
        async with httpx2.AsyncClient(timeout=130) as http:
            answer = await http.post(self.url, content=body, headers={
                "content-type": "application/json", "accept": "application/json, text/event-stream"}
                | signed_headers(self.secret, body, webhook_id=webhook_id))
        return {"status": answer.status_code, "answer": answer.json()}

    async def tools(self) -> list[str]:
        async with httpx2.AsyncClient(auth=SigningAuth(self.secret), timeout=30) as http:
            async with Client(streamable_http_client(self.url, http_client=http)) as client:
                return sorted(tool.name for tool in (await client.list_tools()).tools)


def new_order(order_id: str | None = None, **changes) -> dict:
    return {
        "order_id": order_id or f"ord-{uuid.uuid4().hex[:8]}", "run_id": "local-run", "kind": "new_product",
        "client_name": "Synthetic Client", "request_text": "A synthetic request used only for local tests.",
        "world": {"mcp_url": "http://127.0.0.1:9/mcp", "factory_token": "factory-token-synthetic",
                  "app_token": "app-token-synthetic", "expires_at": "2030-01-01T00:00:00Z"},
        "virtual_now": "2030-01-01T09:00:00Z"} | changes


def new_delivery(product_id: str, request_id: str | None = None, **changes) -> dict:
    return {"product_id": product_id, "request_id": request_id or f"req-{uuid.uuid4().hex[:8]}",
            "kind": "synthetic.note", "virtual_now": "2030-01-01T09:05:00Z", "payload": {"text": "hello"}} | changes


async def rehearse(url: str, secret: str) -> dict:
    """Walk through every tool and record what happened and how long it took."""
    fake, steps = FakeSimHours(url, secret), []

    async def step(name: str, limit_s: float, work, check) -> dict:
        started = time.monotonic()
        data = await work
        seconds = round(time.monotonic() - started, 3)
        steps.append({"step": name, "seconds": seconds, "limit_s": limit_s,
                      "result": "PASS" if check(data) and seconds < limit_s else "FAIL", "answer": data})
        return data

    await step("tools/list", 5, fake.tools(), lambda d: d == ["deliver", "describe", "order_status", "submit_order"])
    await step("describe", 5, fake.data("describe"), lambda d: d["contract_version"] == "1")
    order = new_order()
    first = await step("submit_order", 10, fake.data("submit_order", order), lambda d: d["accepted"])
    await step("submit_order repeated", 10, fake.data("submit_order", order), lambda d: d == first)
    await step("order_status", 5, fake.data("order_status", {"order_id": order["order_id"]}),
               lambda d: d["state"] != "live")
    request = new_delivery(first["product_id"], payload={"event_id": f"evt-{uuid.uuid4().hex[:8]}"})
    answer = await step("deliver", 60, fake.data("deliver", request), lambda d: d["request_id"] == request["request_id"])
    await step("deliver repeated", 60, fake.data("deliver", request), lambda d: d == answer)
    again = request | {"request_id": f"req-{uuid.uuid4().hex[:8]}"}
    await step("event repeated under a new request_id", 60, fake.data("deliver", again),
               lambda d: d["request_id"] == again["request_id"])
    ticket = new_delivery(first["product_id"], kind="ticket.created", payload={"ticket_id": "T-1", "order_id": "O-1"})
    original = await step("deliver with a webhook-id", 60, fake.signed_call("deliver", ticket, "msg-" + ticket["request_id"]),
                          lambda d: d["status"] == 200)
    await step("the same webhook-id, signed again", 60, fake.signed_call("deliver", ticket, "msg-" + ticket["request_id"]),
               lambda d: d == original)
    change = new_order(kind="change", product_id=first["product_id"])
    await step("change order accepted", 10, fake.data("submit_order", change),
               lambda d: d["accepted"] and d["product_id"] == first["product_id"])
    return {"note": "Local simulator with synthetic data; not the official contract check.", "url": url,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "result": "PASS" if all(s["result"] == "PASS" for s in steps) else "FAIL", "steps": steps}


if __name__ == "__main__":
    report = asyncio.run(rehearse(sys.argv[1], os.environ["HARNESS_REGISTRATION_SECRET"]))
    print(json.dumps(report, indent=2))
    sys.exit(report["result"] != "PASS")
