"""Standard Webhooks authentication for every request to the front door.

Follows the lead tutor's clarification of 14 December 2026, which replaces the brief:
no bearer token and no X-SimHours-Signature. The signature covers the raw request bytes,
so it is checked before anything parses them.

A retry of a tool call carries the webhook-id of the first attempt with a new timestamp and
signature (Factory contract v1). It is checked like any other request and gets the first result.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable, Set

from standardwebhooks.webhooks import Webhook, WebhookVerificationError

from .store import Store, digest

log = logging.getLogger(__name__)
MAX_BODY_BYTES = 4 * 1024 * 1024
PUBLIC_PATHS = ("/healthz",)  # everything else needs a valid signature
HEADERS = ("webhook-id", "webhook-timestamp", "webhook-signature")
# Where and when a call happens, not what it asks for. A retry may carry a later clock or fresh run tokens.
RUN_CONTEXT = frozenset({"virtual_now", "world", "model_gateway"})


class BodyTooLarge(Exception):
    pass


async def _read_body(receive) -> bytes | None:
    chunks, size = [], 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise BodyTooLarge
        chunks.append(chunk)
        if not message.get("more_body"):
            return b"".join(chunks)


def _tool_call(body: bytes) -> dict | None:
    """The message, if it is a tool call. Nothing else, such as the handshake, can make the harness act."""
    try:
        message = json.loads(body)
    except ValueError:
        return None
    return message if isinstance(message, dict) and message.get("method") == "tools/call" else None


def _request_digest(message: dict) -> str:
    params = message.get("params")
    params = params if isinstance(params, dict) else {}
    arguments = params.get("arguments")
    if isinstance(arguments, dict):
        arguments = {k: v for k, v in arguments.items() if k not in RUN_CONTEXT}
    return digest([params.get("name"), arguments or {}])


async def _reply(send, status: int, error: str) -> None:
    await _send_json(send, status, {"error": error})


async def _send_json(send, status: int, data: dict) -> None:
    body = json.dumps(data).encode()
    await send({
        "type": "http.response.start", "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})


class SignatureMiddleware:
    """Check the origin, verify, then pass the same bytes on. A tool call runs once for each webhook id."""

    def __init__(self, app, store: Store, secret: Callable[[], str | None], allowed_origins: Set[str] = frozenset()):
        self.app, self.store, self.secret, self.allowed_origins = app, store, secret, allowed_origins
        self._running: dict[str, asyncio.Task] = {}

    async def close(self) -> None:
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope["type"] == "http" and scope["path"] in PUBLIC_PATHS):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None

        # The MCP transport rules: an Origin that is present and not allowed gets 403. Browsers send one,
        # servers normally do not, so a request without it goes on to the signature check.
        origins = [v.decode("latin-1").lower() for k, v in scope["headers"] if k.lower() == b"origin"]
        if any(origin not in self.allowed_origins for origin in origins):
            self.store.record_rejection("", "Origin not allowed")
            log.warning("request refused: origin %r is not allowed", origins[0][:200])
            return await _reply(send, 403, "origin not allowed")

        secret = self.secret()
        if not secret:
            log.error("request refused: no registration secret is configured")
            return await _reply(send, 503, "registration secret not configured")

        pairs = [(k.decode("latin-1").lower(), v.decode("latin-1")) for k, v in scope["headers"]]
        headers = {k: v for k, v in pairs if k in HEADERS}
        repeated = [h for h in HEADERS if sum(k == h for k, _ in pairs) > 1]
        try:
            body = await _read_body(receive)
        except BodyTooLarge:
            return await _reply(send, 413, "request body too large")
        if body is None:
            return None

        webhook_id = headers.get("webhook-id", "")
        try:
            if repeated:
                raise WebhookVerificationError("Repeated signature headers")
            # The library accepts "123.9" and signs "123"; the contract says whole Unix seconds.
            if headers.get("webhook-timestamp") and not re.fullmatch(r"[0-9]{1,12}", headers["webhook-timestamp"]):
                raise WebhookVerificationError("Timestamp is not whole Unix seconds")
            Webhook(secret).verify(body, headers, json_parse=False)
        except WebhookVerificationError as error:
            self.store.record_rejection(webhook_id, str(error))
            log.warning("request refused: %s", error)
            return await _reply(send, 401, "invalid signature")
        except Exception:  # a malformed secret must never let a request through
            log.exception("signature check could not run")
            return await _reply(send, 503, "signature check unavailable")

        message = _tool_call(body) if scope["method"] == "POST" else None
        if message is None:
            return await self.app(scope, _receive_once(body, receive), send)

        # Claimed only after the signature is valid, so a stranger cannot use up ids.
        known = self.store.claim_webhook_id(webhook_id, int(headers["webhook-timestamp"]), _request_digest(message))
        if known["conflict"]:
            self.store.record_rejection(webhook_id, "webhook-id reused for a different request")
            log.warning("request refused: webhook-id %s was used for a different request", webhook_id)
            return await _reply(send, 409, "webhook-id was already used for a different request")
        if known["result"] is not None:
            log.info("webhook-id %s was repeated; its first result is returned", webhook_id)
            return await _send_json(send, 200, {"jsonrpc": "2.0", "id": message.get("id"), "result": known["result"]})

        # No await since the claim, so one task at most runs a call. It goes on when its caller disconnects,
        # because that is when the retry comes.
        task = self._running.get(webhook_id)
        if task is None:
            task = asyncio.create_task(self._run(webhook_id, scope, body))
            self._running[webhook_id] = task
            task.add_done_callback(lambda _: self._running.pop(webhook_id, None))
        status, content_type, answer = await asyncio.shield(task)
        if isinstance(answer, dict):
            return await _send_json(send, status, answer | {"id": message.get("id")} if "jsonrpc" in answer else answer)
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", content_type), (b"content-length", str(len(answer)).encode())]})
        await send({"type": "http.response.body", "body": answer})

    async def _run(self, webhook_id: str, scope, body: bytes) -> tuple[int, bytes, dict | bytes]:
        """Run the call and keep its result. An error is not kept: nothing was done, so a retry may try again."""
        status, content_type, chunks = 500, b"application/json", []

        async def never():
            await asyncio.Event().wait()

        async def collect(event):
            nonlocal status, content_type
            if event["type"] == "http.response.start":
                status = event["status"]
                content_type = dict(event.get("headers", [])).get(b"content-type", content_type)
            elif event["type"] == "http.response.body":
                chunks.append(event.get("body", b""))

        await self.app(scope, _receive_once(body, never), collect)
        raw = b"".join(chunks)
        try:
            answer = json.loads(raw)
        except ValueError:
            return status, content_type, raw
        if not isinstance(answer, dict):
            return status, content_type, raw
        result = answer.get("result")
        if status == 200 and isinstance(result, dict) and not result.get("isError"):
            self.store.keep_webhook_result(webhook_id, result)
        return status, content_type, answer


def _receive_once(body: bytes, then: Callable):
    """The body was read for the signature check; hand the same bytes to the application."""
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await then()

    return receive
