"""Relay transport: the harness connects out to Sim Hours and collects its messages.

Factory contract v1 publishes the loop (next, ack, handle, reply), the item fields `message_id`,
`kind` and `sent_wall_ms`, and what each tool takes and returns. It does not publish which fields
of a `call` hold the tool and its inputs; see VERIFIED_ENVELOPES.

A message is written to disk before it is acknowledged, because Sim Hours does not offer it again
after that. It stays there until Sim Hours has settled the reply, so a crash at any point leaves
either an unacknowledged message or a stored one.

Deadlines run from `sent_wall_ms`. Every wait before the reply is cut to what is left. When nothing is left,
the stored work and the reply still go on, but nobody is kept waiting for them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from .redact import redact_text, register_secret, split_secrets
from .service import ContractError, FrontDoorService
from .store import _Database
from .timeutil import utc_now_iso
from .tools import TOOLS, run_tool
from .world import _classify, _leaves

log = logging.getLogger(__name__)
WAIT_S = 20  # how long Sim Hours holds an empty poll open
CALL_TIMEOUT_S = 10.0
MAX_OUTPUT_BYTES = 64 * 1024
MAX_REFUSALS = 5
REPLY_RESERVE_S = 1.5  # kept free for sending the reply
LIMITS_S = {"describe": 5.0, "submit_order": 10.0, "order_status": 5.0}  # published; `deliver` depends on the product
SETTLED = frozenset({"accepted", "duplicate", "expired", "unknown"})


@dataclass(frozen=True)
class CallEnvelope:
    """Exactly where one known layout of a `call` item holds the tool name and its inputs."""

    tool: tuple[str, ...]
    arguments: tuple[str, ...]
    source: str  # the published schema or recorded message that proves it


# Empty on purpose. Factory contract v1 does not publish the fields of a `call`, and no real one has been seen.
# Until a layout is proven, every call is refused. Add one only together with its source.
VERIFIED_ENVELOPES: tuple[CallEnvelope, ...] = ()


class RelayRefused(Exception):
    """The relay answered, with an error."""


class RelayInbox(_Database):
    """Messages that are not settled yet. An order holds run tokens, so this file is private, is never
    exported, and forgets the content of a message once its reply is settled."""

    def __init__(self, path: Path):
        super().__init__(path, """PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT PRIMARY KEY, kind TEXT NOT NULL, item_json TEXT, reply_json TEXT,
            settled_as TEXT, received_at TEXT NOT NULL, settled_at TEXT);""")
        for row in self.all("SELECT item_json FROM messages WHERE item_json IS NOT NULL"):
            _remember_secrets(json.loads(row["item_json"]))

    def keep(self, message_id: str, kind: str, item: dict[str, Any]) -> None:
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO messages VALUES (?,?,?,NULL,NULL,?,NULL)",
                       (message_id, kind, json.dumps(item), utc_now_iso()))

    def message(self, message_id: str) -> dict[str, Any]:
        return self.one("SELECT * FROM messages WHERE message_id=?", message_id)

    def unsettled(self) -> list[str]:
        return [r["message_id"] for r in
                self.all("SELECT message_id FROM messages WHERE settled_as IS NULL ORDER BY received_at, rowid")]

    def keep_reply(self, message_id: str, reply: dict[str, Any]) -> None:
        with self.tx() as db:
            db.execute("UPDATE messages SET reply_json=? WHERE message_id=? AND reply_json IS NULL",
                       (json.dumps(reply), message_id))

    def settle(self, message_id: str, status: str) -> None:
        """A webhook keeps its content: nothing has acted on it yet."""
        with self.tx() as db:
            db.execute("""UPDATE messages SET settled_as=?, settled_at=?,
                          item_json=CASE kind WHEN 'webhook' THEN item_json END WHERE message_id=?""",
                       (status, utc_now_iso(), message_id))


@dataclass(frozen=True)
class Deadline:
    """The moment a reply is due, in wall-clock time because Sim Hours states when it sent the message."""

    sent_s: float
    limit_s: float

    def spent(self) -> float:
        return max(0.0, time.time() - self.sent_s)

    def left(self) -> float:
        return self.limit_s - self.spent()

    def share(self, normal_s: float, part: float) -> float:
        """A part of the time left. Once the deadline has passed, only the durable work goes on, at normal pace."""
        left = self.left()
        return normal_s if left <= 0 else min(normal_s, left * part)


class Relay:
    def __init__(self, url: str, key: Callable[[], str | None], service: FrontDoorService, inbox: RelayInbox,
                 base_pause_s: float = 1.0):
        self.url, self._key, self.service, self.inbox, self.base_pause_s = url, key, service, inbox, base_pause_s
        self.envelopes = VERIFIED_ENVELOPES
        self._client: Client | None = None
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}

    # --- connection -----------------------------------------------------------------------
    async def run(self) -> None:
        failures = 0
        resumed = False
        try:
            while True:
                if not self._key():
                    await asyncio.sleep(self.base_pause_s)
                    continue
                if not resumed:
                    resumed = True
                    for message_id in self.inbox.unsettled():
                        log.info("relay message %s is picked up again after a restart", message_id)
                        self._start(message_id)
                try:
                    async with _Session(self.url, self._key()) as client:
                        self._client = client
                        log.info("relay connected")
                        while True:
                            answer = await _call(client, "endpoint_inbox_next", {"wait_s": WAIT_S}, WAIT_S + 15)
                            failures = 0
                            if answer.get("item"):
                                self._receive(answer["item"])
                            else:
                                await asyncio.sleep(0.2)  # stays below 600 polls a minute, whatever the relay does
                except (Exception, BaseExceptionGroup) as error:
                    if asyncio.current_task().cancelling():
                        raise
                    failures += 1
                    pause = self._pause(failures)
                    log.warning("relay connection lost (%s); trying again in %.1f s", _reason(error), pause)
                finally:
                    self._client = None
                await asyncio.sleep(pause)
        finally:
            tasks = list(self._tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def _pause(self, failures: int) -> float:
        return min(self.base_pause_s * 2 ** min(failures - 1, 5), 30) * random.uniform(0.75, 1.25)

    async def _send(self, tool: str, arguments: dict[str, Any], timeout_s: float, *, fresh: bool) -> dict[str, Any]:
        """Use the open connection first. A repeat opens its own, in case the open one is dead."""
        if self._client is not None and not fresh:
            return await _call(self._client, tool, arguments, timeout_s)
        async with asyncio.timeout(timeout_s), _Session(self.url, self._key() or "") as client:
            return await _call(client, tool, arguments, timeout_s)

    # --- messages -------------------------------------------------------------------------------
    def _receive(self, item: dict[str, Any]) -> None:
        message_id, kind = item.get("message_id"), item.get("kind")
        _remember_secrets(item)
        if not isinstance(message_id, str) or not message_id:
            log.error("relay item without a message_id, so it cannot be answered: %s", shape(item))
            return
        self.inbox.keep(message_id, str(kind), item)  # before the acknowledgement; see the top of this file
        self._start(message_id)

    def _start(self, message_id: str) -> None:
        """A message offered again while it is being handled is only acknowledged again."""
        busy = ("handle", message_id) in self._tasks
        key = ("acknowledge" if busy else "handle", message_id)
        if key not in self._tasks:
            work = self._acknowledge(message_id, Deadline(time.time(), CALL_TIMEOUT_S)) if busy else self._handle(message_id)
            task = asyncio.create_task(work)
            self._tasks[key] = task
            task.add_done_callback(lambda _: self._tasks.pop(key, None))

    async def _handle(self, message_id: str) -> None:
        try:
            row = self.inbox.message(message_id)
            kind, item = row["kind"], json.loads(row["item_json"] or "{}")
            call = ("describe", {}) if kind in ("health", "probe") else read_call(item, self.envelopes) if kind == "call" else None
            deadline = self._deadline(item, row["received_at"], call)
            acknowledged = asyncio.create_task(self._acknowledge(message_id, deadline))
            try:
                if row["reply_json"] is None:
                    self.inbox.keep_reply(message_id, await self._answer_safely(kind, item, call, deadline))
                # The acknowledgement was sent first. It is waited for only as long as the reply can spare.
                await asyncio.wait({acknowledged}, timeout=max(0.0, deadline.left() - REPLY_RESERVE_S))
                await self._reply(message_id, kind, json.loads(self.inbox.message(message_id)["reply_json"]), deadline)
                await acknowledged
            finally:
                acknowledged.cancel()
        except Exception:  # still unsettled, so a new offer or a restart takes it up again
            log.exception("relay message %s could not be handled", message_id)

    def _deadline(self, item: dict[str, Any], received_at: str, call: tuple[str, dict[str, Any]] | None) -> Deadline:
        received = datetime.fromisoformat(received_at).timestamp()
        sent = item.get("sent_wall_ms")
        # A clock that runs ahead of ours must not give us extra time.
        sent_s = min(sent / 1000, received) if isinstance(sent, (int, float)) else received
        name, arguments = call or ("describe", {})
        return Deadline(sent_s, LIMITS_S.get(name) or self.service.deliver_limit_s(str(arguments.get("product_id"))))

    async def _acknowledge(self, message_id: str, deadline: Deadline) -> None:
        """Without an acknowledgement Sim Hours offers the message again after 30 s, which is harmless."""
        for attempt in range(3):
            try:
                await self._send("endpoint_inbox_ack", {"message_id": message_id},
                                 deadline.share(CALL_TIMEOUT_S, 0.5), fresh=attempt > 0)
                return
            except (Exception, BaseExceptionGroup) as error:
                if asyncio.current_task().cancelling():
                    raise
                log.warning("relay message %s was not acknowledged (%s)", message_id, _reason(error))
                await asyncio.sleep(deadline.share(self._pause(attempt + 1), 0.25))

    async def _reply(self, message_id: str, kind: str, reply: dict[str, Any], deadline: Deadline) -> None:
        """Send until the relay settles it. A lost answer is harmless: the relay calls the repeat a duplicate."""
        attempt = refusals = 0
        while True:
            attempt += 1
            try:
                # The first try may use all the time left. Cutting it short could only make a reply late.
                timeout = deadline.share(CALL_TIMEOUT_S, 0.5) if deadline.left() > REPLY_RESERVE_S else CALL_TIMEOUT_S
                status = (await self._send("endpoint_reply", {"message_id": message_id} | reply, timeout,
                                           fresh=attempt > 1)).get("status")
                if status not in SETTLED:
                    raise RelayRefused(f"unexpected status {status!r}")
                self.inbox.settle(message_id, status)
                log.log(logging.INFO if status in ("accepted", "duplicate") else logging.WARNING,
                        "relay %s %s: reply %s %.1f s after it was sent%s", kind, message_id, status, deadline.spent(),
                        f", with error {reply['error']['code']}" if "error" in reply else "")
                return
            except (Exception, BaseExceptionGroup) as error:
                if asyncio.current_task().cancelling():
                    raise
                refusals += isinstance(error, RelayRefused)
                log.warning("reply to relay message %s was not accepted (%s)", message_id, _reason(error))
                if refusals >= MAX_REFUSALS:
                    self.inbox.settle(message_id, "refused")
                    log.error("the relay refused the reply to %s %d times; giving up", message_id, refusals)
                    return
            await asyncio.sleep(deadline.share(self._pause(attempt), 0.25))

    async def _answer_safely(self, kind: str, item: dict[str, Any], call, deadline: Deadline) -> dict[str, Any]:
        """Once acknowledged, a message is not offered again, so an unexpected error is tried again here.
        Repeating is safe, also after a crash: orders and deliveries are stored once under their own ids."""
        for attempt in range(1, 4):
            try:
                return await self._answer(kind, item, call, deadline)
            except Exception:
                log.exception("relay %s %s failed on attempt %d", kind, item["message_id"], attempt)
                await asyncio.sleep(deadline.share(self._pause(attempt) / 4, 0.25))
        return _error("internal_error")

    async def _answer(self, kind: str, item: dict[str, Any], call, deadline: Deadline) -> dict[str, Any]:
        log.info("relay %s received %.1f s after it was sent; fields: %s", kind, deadline.spent(), shape(item))
        if kind == "webhook":
            log.error("relay webhook %s is kept but not acted on: no app handles webhooks yet", item["message_id"])
            return _error("webhook_not_supported")
        if kind not in ("health", "probe", "call"):
            return _error("unknown_kind")
        if call is None:
            log.error("relay call refused, because its layout is not a verified one; fields: %s", shape(item))
            return _error("unrecognized_call")
        name, arguments = call
        try:
            output = _without_nul(await run_tool(self.service, name, arguments, deadline.spent()))
        except ContractError as error:
            log.warning("relay call to %s cannot be answered: %s", name, error)
            return _error("invalid_call")
        if len(json.dumps(output).encode()) > MAX_OUTPUT_BYTES:
            return _error("output_too_large")
        return {"output": output}


def _error(code: str) -> dict[str, Any]:
    return {"error": {"code": code}}


def read_call(item: dict[str, Any], envelopes: Iterable[CallEnvelope]) -> tuple[str, dict[str, Any]] | None:
    """Read the call from the fields of a known layout and from nowhere else. No match, or two, is not a call."""
    found = []
    for envelope in envelopes:
        name, arguments = _at(item, envelope.tool), _at(item, envelope.arguments)
        if isinstance(name, str) and name in TOOLS and isinstance(arguments, dict):
            found.append((name, arguments))
    return found[0] if len(found) == 1 else None


def _at(value: Any, path: tuple[str, ...]) -> Any:
    for field in path:
        value = value.get(field) if isinstance(value, dict) else None
    return value


def shape(value: Any, depth: int = 3) -> str:
    """Field names and types, never values: they may be tokens or customer text."""
    if isinstance(value, dict) and depth:
        return "{" + ", ".join(f"{str(k)[:40]}: {shape(v, depth - 1)}" for k, v in list(value.items())[:30]) + "}"
    return type(value).__name__


def _without_nul(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_nul(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_nul(v) for v in value]
    return value.replace("\0", "") if isinstance(value, str) else value


def _remember_secrets(item: dict[str, Any]) -> None:
    for value in split_secrets(item)[1].values():
        register_secret(value)


class _Session:
    """One MCP session with the relay. Keeps the HTTP status, which the SDK hides."""

    def __init__(self, url: str, key: str):
        self.statuses: list[int] = []

        async def note(response: httpx2.Response) -> None:
            self.statuses.append(response.status_code)
        self._http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=WAIT_S + 15,
                                        event_hooks={"response": [note]})
        self._client = Client(streamable_http_client(url, http_client=self._http))

    async def __aenter__(self) -> Client:
        await self._http.__aenter__()
        try:
            async with asyncio.timeout(CALL_TIMEOUT_S):
                return await self._client.__aenter__()
        except BaseException as error:
            await self._http.__aexit__(None, None, None)
            if self.statuses and self.statuses[-1] >= 400 and not isinstance(error, asyncio.CancelledError):
                raise ConnectionError(f"HTTP {self.statuses[-1]}") from None
            raise

    async def __aexit__(self, *error) -> None:
        try:
            await self._client.__aexit__(*error)
        finally:
            await self._http.__aexit__(None, None, None)


async def _call(client: Client, tool: str, arguments: dict[str, Any], timeout_s: float) -> dict[str, Any]:
    async with asyncio.timeout(timeout_s):
        result = await client.call_tool(tool, arguments)
    data = result.structured_content
    text = "".join(getattr(part, "text", "") for part in result.content)
    if result.is_error:
        raise RelayRefused(text[:200])
    if data is None:
        try:
            data = json.loads(text)
        except ValueError:
            raise RelayRefused("the answer is not JSON") from None
    if not isinstance(data, dict):
        raise RelayRefused("the answer is not an object")
    return data


def _reason(error: BaseException) -> str:
    if isinstance(error, (RelayRefused, ConnectionError)):
        return redact_text(f"{type(error).__name__}: {error}")
    return redact_text(_classify(_leaves(error), None).text)
