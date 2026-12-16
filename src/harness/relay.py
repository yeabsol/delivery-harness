"""Relay transport: the harness connects out to Sim Hours and collects its messages.

The relay's own `tools/list` gives the fields of an item: `message_id`, `run_id`, `kind`, `deadline`;
`tool` and `args` for a call or a health check; `type`, `webhook_id` and `body` for a webhook; `request`
for a probe. A real health check, recorded on 15 December 2026, has the same fields
(evidence/m1-relay-live).

A message is written to disk before it is acknowledged, because Sim Hours does not offer it again
after that. It stays there until Sim Hours has settled the reply, so a crash at any point leaves
either an unacknowledged message or a stored one.

`deadline` is the moment a reply is due. Every relay call and pause before it is cut to what is left, and none
starts after it. A reply that missed it is sent by a separate recovery step, which never runs a tool.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
from collections.abc import Callable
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
SHORT_LIMIT_S = 5.0  # for such a call there is no time to open a new connection
WARM_EVERY_S = 10.0  # keeps two connections open beside the poll, for an acknowledgement and a reply
RECOVERY_TIMEOUT_S = 5.0  # for each late reply; never used while a reply can still be on time
LIMITS_S = {"describe": 5.0, "submit_order": 10.0, "order_status": 5.0}  # published; `deliver` depends on the product
SETTLED = frozenset({"accepted", "duplicate", "expired", "unknown"})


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
        with self.tx() as db:
            db.execute("UPDATE messages SET settled_as=?, settled_at=?, item_json=NULL WHERE message_id=?",
                       (status, utc_now_iso(), message_id))


@dataclass(frozen=True)
class Deadline:
    """The moment a reply is due, in wall-clock time because Sim Hours states it that way."""

    due_s: float
    limit_s: float  # the whole time the contract gives for this tool

    def left(self) -> float:
        return self.due_s - time.time()

    def spent(self) -> float:
        return max(0.0, self.limit_s - self.left())

    def share(self, normal_s: float, part: float) -> float:
        """A part of the time left, and nothing once the deadline has passed."""
        return max(0.0, min(normal_s, self.left() * part))


class Relay:
    def __init__(self, url: str, key: Callable[[], str | None], service: FrontDoorService, inbox: RelayInbox,
                 base_pause_s: float = 1.0):
        self.url, self._key, self.service, self.inbox, self.base_pause_s = url, key, service, inbox, base_pause_s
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
                    session = _Session(self.url, self._key())
                    async with session as client, _background(session.keep_warm()):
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
        if self.inbox.message(message_id)["settled_as"] == "expired":  # final, so nothing is sent or done again
            log.info("relay message %s has already expired; the new offer is ignored", message_id)
            return
        self._start(message_id)

    def _start(self, message_id: str) -> None:
        """A message offered again while it is being handled is only acknowledged again."""
        busy = ("handle", message_id) in self._tasks
        key = ("acknowledge" if busy else "handle", message_id)
        if key not in self._tasks:
            work = self._acknowledge(message_id, self._read(message_id)[-1]) if busy else self._handle(message_id)
            task = asyncio.create_task(work)
            self._tasks[key] = task
            task.add_done_callback(lambda _: self._tasks.pop(key, None))

    def _read(self, message_id: str):
        row = self.inbox.message(message_id)
        kind, item = row["kind"], json.loads(row["item_json"] or "{}")
        call = ("describe", {}) if kind == "health" else read_call(item) if kind == "call" else None
        return row, kind, item, call, self._deadline(item, row["received_at"], call)

    async def _handle(self, message_id: str) -> None:
        try:
            row, kind, item, call, deadline = self._read(message_id)
            acknowledged = asyncio.create_task(self._acknowledge(message_id, deadline))
            try:
                if row["reply_json"] is None:
                    self.inbox.keep_reply(message_id, await self._answer_safely(kind, item, call, deadline))
                # The acknowledgement was sent first. It is waited for only as long as the reply can spare.
                spare = 0.0 if deadline.limit_s <= SHORT_LIMIT_S else max(0.0, deadline.left() - REPLY_RESERVE_S)
                await asyncio.wait({acknowledged}, timeout=spare)
                reply = json.loads(self.inbox.message(message_id)["reply_json"])
                settled = await self._reply(message_id, kind, reply, deadline)
                await acknowledged
                if not settled:
                    log.warning("relay %s %s: the deadline passed before a reply was settled", kind, message_id)
                    await self._reply(message_id, kind, reply, deadline, late=True)
            finally:
                acknowledged.cancel()
        except Exception:  # still unsettled, so a new offer or a restart takes it up again
            log.exception("relay message %s could not be handled", message_id)

    def _deadline(self, item: dict[str, Any], received_at: str, call: tuple[str, dict[str, Any]] | None) -> Deadline:
        received = datetime.fromisoformat(received_at).timestamp()
        name, arguments = call or ("describe", {})
        limit_s = LIMITS_S.get(name) or self.service.deliver_limit_s(str(arguments.get("product_id")))
        due = _moment(item.get("deadline"))
        if due is None:
            log.warning("relay message %s has no readable deadline; counting from its arrival", item.get("message_id"))
            due = received + limit_s
        # A clock that runs ahead of ours must not give us extra time.
        return Deadline(min(due, received + limit_s), limit_s)

    async def _acknowledge(self, message_id: str, deadline: Deadline) -> None:
        """Without an acknowledgement Sim Hours offers the message again after 30 s, which is harmless.
        After the deadline there is none: the late reply settles the message."""
        for attempt in range(3):
            if deadline.left() <= 0:
                return
            try:
                await self._send("endpoint_inbox_ack", {"message_id": message_id},
                                 deadline.share(CALL_TIMEOUT_S, 0.5), fresh=attempt > 0)
                return
            except (Exception, BaseExceptionGroup) as error:
                if asyncio.current_task().cancelling():
                    raise
                log.warning("relay message %s was not acknowledged (%s)", message_id, _reason(error))
                await asyncio.sleep(deadline.share(self._pause(attempt + 1), 0.25))

    async def _reply(self, message_id: str, kind: str, reply: dict[str, Any], deadline: Deadline, *,
                     late: bool = False) -> bool:
        """Send the stored reply until the relay settles it, or until the deadline if it can still be on time.
        A lost answer is harmless: the relay calls the repeat a duplicate. Says whether it is settled."""
        attempt = refusals = 0
        while late or deadline.left() > 0:
            attempt += 1
            try:
                # Near the end one try gets all that is left, because there is no time for a second one.
                timeout = (RECOVERY_TIMEOUT_S if late else
                           deadline.share(CALL_TIMEOUT_S, 0.5 if deadline.left() > REPLY_RESERVE_S else 1.0))
                status = (await self._send("endpoint_reply", {"message_id": message_id} | reply, timeout,
                                           fresh=late or (attempt > 1 and deadline.limit_s > SHORT_LIMIT_S))).get("status")
                if status not in SETTLED:
                    raise RelayRefused(f"unexpected status {status!r}")
                self.inbox.settle(message_id, status)
                log.log(logging.INFO if status in ("accepted", "duplicate") else logging.WARNING,
                        "relay %s %s: reply %s %.1f s before its deadline%s", kind, message_id, status, deadline.left(),
                        f", with error {reply['error']['code']}" if "error" in reply else "")
                return True
            except (Exception, BaseExceptionGroup) as error:
                if asyncio.current_task().cancelling():
                    raise
                refusals += isinstance(error, RelayRefused)
                log.warning("reply to relay message %s was not accepted (%s)", message_id, _reason(error))
                if refusals >= MAX_REFUSALS:
                    self.inbox.settle(message_id, "refused")
                    log.error("the relay refused the reply to %s %d times; giving up", message_id, refusals)
                    return True
            await asyncio.sleep(self._pause(attempt) if late else deadline.share(self._pause(attempt), 0.25))
        return False

    async def _answer_safely(self, kind: str, item: dict[str, Any], call, deadline: Deadline) -> dict[str, Any]:
        """Once acknowledged, a message is not offered again, so an unexpected error is tried again here.
        Repeating is safe, also after a crash: orders and deliveries are stored once under their own ids."""
        for attempt in range(1, 4):
            try:
                return await self._answer(kind, item, call, deadline)
            except Exception:
                log.exception("relay %s %s failed on attempt %d", kind, item["message_id"], attempt)
                pause = self._pause(attempt) / 4  # this is our own work, so it also goes on after the deadline
                await asyncio.sleep(deadline.share(pause, 0.25) if deadline.left() > 0 else pause)
        return _error("internal_error")

    async def _answer(self, kind: str, item: dict[str, Any], call, deadline: Deadline) -> dict[str, Any]:
        log.info("relay %s received %.1f s before its deadline; fields: %s", kind, deadline.left(), shape(item))
        if kind == "webhook":
            return self._accept_webhook(item)
        if kind == "probe":
            log.error("relay probe refused: its request is not described, and no app is served over the relay yet")
            return _error("probe_not_supported")
        if kind not in ("health", "call"):
            return _error("unknown_kind")
        if call is None:
            log.error("relay call refused, because it does not have the published fields; fields: %s", shape(item))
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


    def _accept_webhook(self, item: dict[str, Any]) -> dict[str, Any]:
        """The reply to a webhook is empty and only says that it is stored. The envelope is in `body`."""
        body = item.get("body")
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except ValueError:
                body = None
        body = body if isinstance(body, dict) else {}
        kind, data = body.get("type") or item.get("type"), body.get("data")
        run_id, webhook_id, at = item.get("run_id"), item.get("webhook_id"), body.get("timestamp") or item.get("sent_at")
        if not all(isinstance(v, str) and v for v in (run_id, webhook_id, kind, at)) or not isinstance(data, dict):
            log.error("relay webhook refused, because it does not have the published fields; fields: %s", shape(item))
            return _error("unrecognized_webhook")
        try:
            self.service.accept_webhook(run_id, webhook_id, kind, data, at)
        except ContractError as error:
            log.warning("relay webhook %s cannot be used: %s", webhook_id, error)
            return _error("invalid_webhook")
        return {"output": {}}


def _error(code: str) -> dict[str, Any]:
    return {"error": {"code": code}}


def read_call(item: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Read the call from the two published fields and from nowhere else."""
    name, arguments = item.get("tool"), item.get("args")
    if isinstance(name, str) and name in TOOLS and isinstance(arguments, dict):
        return name, arguments
    return None


def _moment(value: Any) -> float | None:
    """Seconds since 1970 for a date and time with its time zone."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return moment.timestamp() if moment.tzinfo else None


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
        self._url = url
        self._http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=WAIT_S + 15,
                                        limits=httpx2.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=120),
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


    async def keep_warm(self) -> None:
        """Opening a connection can take seconds, and a health check has five in all."""
        async def touch() -> None:
            try:
                await self._http.get(httpx2.URL(self._url).join("/robots.txt"), timeout=CALL_TIMEOUT_S)
            except httpx2.HTTPError:
                pass  # the poll notices a lost connection
        while True:
            await asyncio.gather(touch(), touch())
            await asyncio.sleep(WARM_EVERY_S)


@contextlib.asynccontextmanager
async def _background(work):
    task = asyncio.create_task(work)
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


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
