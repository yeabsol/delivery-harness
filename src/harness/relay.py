"""Relay transport: the harness connects out to Sim Hours and collects its messages.

Factory contract v1 publishes the loop (next, ack, handle, reply), the item fields `message_id`,
`kind` and `sent_wall_ms`, and what each tool takes and returns. It does not publish which fields
of a `call` hold the tool and its inputs, so `read_call` recognises them by their content.

A message is written to disk before it is acknowledged, because Sim Hours does not offer it again
after that. It stays there until Sim Hours has settled the reply, so a crash at any point leaves
either an unacknowledged message or a stored one.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections.abc import Callable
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
        """A webhook keeps its content: nothing has acted on it yet."""
        with self.tx() as db:
            db.execute("""UPDATE messages SET settled_as=?, settled_at=?,
                          item_json=CASE kind WHEN 'webhook' THEN item_json END WHERE message_id=?""",
                       (status, utc_now_iso(), message_id))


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

    async def _send(self, tool: str, arguments: dict[str, Any], *, fresh: bool) -> dict[str, Any]:
        """Use the open connection first. A repeat opens its own, in case the open one is dead."""
        if self._client is not None and not fresh:
            return await _call(self._client, tool, arguments, CALL_TIMEOUT_S)
        async with asyncio.timeout(2 * CALL_TIMEOUT_S), _Session(self.url, self._key() or "") as client:
            return await _call(client, tool, arguments, CALL_TIMEOUT_S)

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
        key, work = (("acknowledge", message_id), self._acknowledge) if busy else (("handle", message_id), self._handle)
        if key not in self._tasks:
            task = asyncio.create_task(work(message_id))
            self._tasks[key] = task
            task.add_done_callback(lambda _: self._tasks.pop(key, None))

    async def _handle(self, message_id: str) -> None:
        try:
            row = self.inbox.message(message_id)
            acknowledged = asyncio.create_task(self._acknowledge(message_id))
            try:
                if row["reply_json"] is None:
                    self.inbox.keep_reply(message_id, await self._answer_safely(row["kind"], json.loads(row["item_json"])))
                await acknowledged
            finally:
                acknowledged.cancel()
            await self._reply(message_id, row["kind"], json.loads(self.inbox.message(message_id)["reply_json"]))
        except Exception:  # still unsettled, so a new offer or a restart takes it up again
            log.exception("relay message %s could not be handled", message_id)

    async def _acknowledge(self, message_id: str) -> None:
        """Without an acknowledgement Sim Hours offers the message again after 30 s, which is harmless."""
        for attempt in range(3):
            try:
                await self._send("endpoint_inbox_ack", {"message_id": message_id}, fresh=attempt > 0)
                return
            except (Exception, BaseExceptionGroup) as error:
                if asyncio.current_task().cancelling():
                    raise
                log.warning("relay message %s was not acknowledged (%s)", message_id, _reason(error))
                await asyncio.sleep(self._pause(attempt + 1))

    async def _reply(self, message_id: str, kind: str, reply: dict[str, Any]) -> None:
        """Send until the relay settles it. A lost answer is harmless: the relay calls the repeat a duplicate."""
        attempt = refusals = 0
        while True:
            attempt += 1
            try:
                status = (await self._send("endpoint_reply", {"message_id": message_id} | reply, fresh=attempt > 1)).get("status")
                if status not in SETTLED:
                    raise RelayRefused(f"unexpected status {status!r}")
                self.inbox.settle(message_id, status)
                log.log(logging.INFO if status in ("accepted", "duplicate") else logging.WARNING,
                        "relay %s %s: reply %s%s", kind, message_id, status,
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
            await asyncio.sleep(self._pause(attempt))

    async def _answer_safely(self, kind: str, item: dict[str, Any]) -> dict[str, Any]:
        """Once acknowledged, a message is not offered again, so an unexpected error is tried again here.
        Repeating is safe, also after a crash: orders and deliveries are stored once under their own ids."""
        for attempt in range(1, 4):
            try:
                return await self._answer(kind, item)
            except Exception:
                log.exception("relay %s %s failed on attempt %d", kind, item["message_id"], attempt)
                await asyncio.sleep(self._pause(attempt) / 4)
        return _error("internal_error")

    async def _answer(self, kind: str, item: dict[str, Any]) -> dict[str, Any]:
        sent = item.get("sent_wall_ms")
        spent = max(0.0, time.time() - sent / 1000) if isinstance(sent, (int, float)) else 0.0
        log.info("relay %s received %.1f s after it was sent; fields: %s", kind, spent, shape(item))
        if kind in ("health", "probe"):
            name, arguments = "describe", {}
        elif kind == "call":
            found = read_call(item)
            if found is None:
                log.error("relay call not recognised; fields: %s", shape(item))
                return _error("unrecognized_call")
            name, arguments = found
        elif kind == "webhook":
            log.error("relay webhook %s is kept but not acted on: no app handles webhooks yet", item["message_id"])
            return _error("webhook_not_supported")
        else:
            return _error("unknown_kind")
        try:
            output = _without_nul(await run_tool(self.service, name, arguments, spent))
        except ContractError as error:
            log.warning("relay call to %s cannot be answered: %s", name, error)
            return _error("invalid_call")
        if len(json.dumps(output).encode()) > MAX_OUTPUT_BYTES:
            return _error("output_too_large")
        return {"output": output}


def _error(code: str) -> dict[str, Any]:
    return {"error": {"code": code}}


def read_call(item: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Find the tool and its inputs without assuming field names, which the contract does not publish.

    The tool is the outermost text that equals one of the four tool names. Its inputs are the outermost object
    next to it that has all the fields that tool requires. Anything unclear is not a call.
    """
    level = [{field: value for field, value in item.items() if field not in ("message_id", "kind")}]
    for _ in range(4):
        named = [(part, value) for part in level for value in part.values() if isinstance(value, str) and value in TOOLS]
        if named:
            if len(named) > 1:
                return None
            part, name = named[0]
            needed = {f for f, info in TOOLS[name][0].model_fields.items() if info.is_required()}
            if not needed:
                return name, {}
            inner = _objects([part])
            while inner:
                fitting = [candidate for candidate in inner if needed <= candidate.keys()]
                if fitting:
                    return (name, fitting[0]) if len(fitting) == 1 else None
                inner = _objects(inner)
            return None
        level = _objects(level)
    return None


def _objects(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [value for part in parts for value in part.values() if isinstance(value, dict)]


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
