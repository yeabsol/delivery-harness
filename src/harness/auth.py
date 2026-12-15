"""Standard Webhooks authentication for every request to the front door.

Follows the lead tutor's clarification of 14 December 2026, which replaces the brief:
no bearer token and no X-SimHours-Signature. The signature covers the raw request bytes,
so it is checked before anything parses them.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Set

from standardwebhooks.webhooks import Webhook, WebhookVerificationError

from .store import Store

log = logging.getLogger(__name__)
MAX_BODY_BYTES = 4 * 1024 * 1024
PUBLIC_PATHS = ("/healthz",)  # everything else needs a valid signature
HEADERS = ("webhook-id", "webhook-timestamp", "webhook-signature")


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


async def _reply(send, status: int, error: str) -> None:
    body = json.dumps({"error": error}).encode()
    await send({
        "type": "http.response.start", "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})


class SignatureMiddleware:
    """Check the origin, verify, then claim the webhook id, then pass the same bytes on."""

    def __init__(self, app, store: Store, secret: Callable[[], str | None], allowed_origins: Set[str] = frozenset()):
        self.app, self.store, self.secret, self.allowed_origins = app, store, secret, allowed_origins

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

        # Claimed only after the signature is valid, so a stranger cannot use up ids.
        if not self.store.claim_webhook_id(webhook_id, int(headers["webhook-timestamp"])):
            self.store.record_rejection(webhook_id, "Repeated webhook-id")
            log.warning("request refused: repeated webhook-id %s", webhook_id)
            return await _reply(send, 409, "repeated webhook-id")

        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)
