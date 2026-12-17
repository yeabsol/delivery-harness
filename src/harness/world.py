"""Client for the world's tools (MCP over Streamable HTTP).

Two separate roles, each built with one token only:
* factory: questions, the brief and the practice copy of the services
* app: the live copy of the services

Factory contract v1 names the control operations. Everything else is a scenario service, where
"every call that changes something takes an idempotency_key".
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import Callable, Set
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from .store import CredentialStore, Store, digest

log = logging.getLogger(__name__)
Role = Literal["factory", "app"]
RETRY_STATUS = {429, 502, 503, 504}
# How the world reports an outage inside a tool result is not published yet, so this is a setting.
# Control operations by name; none takes a key. `view` reads, `practice_reset` always leads to the same state, and the
# contract calls `mark_build_complete` idempotent per run. It promises nothing for the others, so they are sent once.
CONTROL_REPEATABLE = frozenset({"view", "practice_reset", "mark_build_complete"})
CONTROL_ONCE = frozenset({"ask_person", "report_change_live"})
DEFAULT_TRANSIENT = re.compile(r"\b(429|502|503|504)\b|temporarily unavailable|service unavailable|timed? ?out", re.I)


TRANSIENT_CODES = frozenset({"unavailable", "timeout", "rate_limited"})


class KeptOpen(httpx2.AsyncBaseTransport):
    """One connection pool for the many short sessions of a live app, so each call does not set up TLS again."""

    def __init__(self):
        self._inner = httpx2.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        return await self._inner.handle_async_request(request)

    async def aclose(self):
        return None  # a session ends; the pool stays until the harness does

    async def close(self):
        await self._inner.aclose()


class WorldError(Exception):
    """A call the world refused, or that cannot safely be repeated."""


class WorldUnavailable(WorldError):
    """Retries are used up. The caller should keep the work and try again later with the same key."""


class WorldOutcomeUnknown(WorldError):
    """A call without a key may have been carried out. Look at the world's state before doing anything again."""


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 4
    base_delay_s: float = 0.5
    max_delay_s: float = 8.0
    call_timeout_s: float = 20.0

    def delay(self, attempt: int) -> float:
        return min(self.base_delay_s * 2 ** (attempt - 1), self.max_delay_s) * random.uniform(0.75, 1.25)


@dataclass
class _Entry:
    result: dict[str, Any] | None = None


@dataclass(frozen=True)
class OperationLog:
    """Remembers control operations of one order on disk, because the world takes no key for them."""

    store: Store
    product_id: str
    order_id: str

    @contextmanager
    def record(self, tool: str, arguments: dict[str, Any], was_sent: Callable[[], bool]):
        key = f"control:{self.order_id}:{digest([tool, arguments])}"
        known = self.store.begin_action(self.product_id, key, tool, arguments)
        if known["status"] == "started":
            raise WorldOutcomeUnknown(f"{tool}: an earlier attempt may have been carried out, so it is not repeated")
        entry = _Entry(known["result"])
        try:
            yield entry
        except BaseException:
            if not was_sent():
                self.store.forget_action(self.product_id, key)
            raise  # once sent, the entry stays "started" until someone has looked
        if known["status"] == "new":
            self.store.finish_action(self.product_id, key, entry.result)


class WorldClient:
    """Opens one connection per call. Slower than a kept session, but nothing breaks when the world restarts."""

    def __init__(self, url: str, token: str, role: Role, *, retry: RetryPolicy = RetryPolicy(),
                 transient: re.Pattern[str] = DEFAULT_TRANSIENT, transport: httpx2.AsyncBaseTransport | None = None,
                 reads: Set[str] = frozenset(), operations: OperationLog | None = None, open_envelope: bool = True):
        """`reads` names services that were checked to change nothing, for a world that does not mark them itself."""
        if not url or not token:
            raise ValueError(f"the {role} client needs the world address and its own token")
        self.url, self.role, self.retry, self.transient = url, role, retry, transient
        self._token, self._transport = token, transport
        self.reads, self._operations = frozenset(reads), operations
        self.open_envelope = open_envelope  # the interim mode opens it itself and stays as it ran on 16 December
        self._schemas: dict[str, dict[str, Any]] | None = None

    def __repr__(self) -> str:
        return f"WorldClient(role={self.role!r}, url={self.url!r})"

    @classmethod
    def for_order(cls, store: Store, credentials: CredentialStore, order_id: str, role: Role, **options) -> WorldClient:
        order = store.order(order_id)
        if order is None:
            raise ValueError(f"unknown order {order_id!r}")
        world = json.loads(order["public_json"])["world"]
        token = credentials.get(order_id, f"world.{role}_token")
        return cls(world.get("mcp_url", ""), token or "", role,
                   operations=OperationLog(store, order["product_id"], order_id), **options)

    async def tools(self, refresh: bool = False) -> dict[str, dict[str, Any]]:
        """The world's own description of its tools. Read at run time, never assumed."""
        if self._schemas is None or refresh:
            async def read(client: Client):
                found, cursor = {}, None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    for tool in page.tools:
                        found[tool.name] = {
                            "description": tool.description or "", "input_schema": tool.input_schema,
                            "output_schema": tool.output_schema,
                            "read_only": tool.annotations.read_only_hint if tool.annotations else None}
                    cursor = page.next_cursor
                    if not cursor:
                        return found
            self._schemas = await self._with_retry("tools/list", read, repeatable=lambda: True)
        return self._schemas

    async def call(self, tool: str, arguments: dict[str, Any] | None = None, *,
                   idempotency_key: str | None = None) -> Any:
        """Call a tool. An error, even a 503, does not prove that the service did nothing. Therefore:

        * a service that takes a key always gets one, and every retry sends the same key
        * a service without a key is called only if it is known to be a read; otherwise nothing is sent
        * a control operation that takes effect once is recorded first and never sent a second time
        """
        schemas = await self.tools()
        if tool not in schemas:
            raise WorldError(f"the world offers no tool named {tool!r} to the {self.role} role")
        takes_key = "idempotency_key" in (schemas[tool]["input_schema"].get("properties") or {})
        arguments = dict(arguments or {})
        if "idempotency_key" in arguments:
            raise WorldError("pass idempotency_key as its own argument")
        if takes_key:
            if not idempotency_key:
                raise WorldError(f"{tool} changes something and needs an idempotency key")
            arguments["idempotency_key"] = idempotency_key
        elif idempotency_key:
            raise WorldError(f"{tool} does not accept an idempotency key")
        once = tool in CONTROL_ONCE and not takes_key
        if not (takes_key or once or tool in CONTROL_REPEATABLE or self._is_read(tool, schemas[tool]["read_only"])):
            raise WorldError(f"{tool} may change something but takes no idempotency key, so it was not sent")

        sent = False

        async def send(client: Client):
            nonlocal sent
            sent = True
            # Each call opens a new session, and the SDK would list every tool again to check the answer's schema.
            client.session._tool_output_schemas.setdefault(tool, schemas[tool]["output_schema"])
            result = await client.call_tool(tool, arguments)
            data = result.structured_content
            if data is None:
                text = "".join(getattr(part, "text", "") for part in result.content)
                try:
                    data = json.loads(text)
                except ValueError:
                    data = text
            if result.is_error:
                text = data if isinstance(data, str) else json.dumps(data)
                if self.transient.search(text):
                    raise _Refused(text[:300])
                raise _Rejected(text[:300])
            return _opened(data, self.transient) if self.open_envelope else data

        # A failure before sending, such as no connection, is known to have changed nothing.
        def perform():
            return self._with_retry(tool, send, repeatable=lambda: not once or not sent)

        if not once:
            return await perform()
        if self._operations is None:
            raise WorldError(f"{tool} takes effect once, so it needs the operation log of its order")
        with self._operations.record(tool, arguments, was_sent=lambda: sent) as entry:
            if entry.result is None:
                entry.result = {"value": await perform()}
        return entry.result["value"]

    def _is_read(self, tool: str, marked: bool | None) -> bool:
        """The world's own marking decides; our list only fills in where the world says nothing."""
        return tool in self.reads if marked is None else marked

    async def _with_retry(self, label: str, action, *, repeatable: Callable[[], bool]) -> Any:
        last = ""
        for attempt in range(1, self.retry.attempts + 1):
            statuses: list[int] = []

            async def note_status(response: httpx2.Response) -> None:
                # The SDK turns every failed answer into the same internal error, so keep the real status here.
                statuses.append(response.status_code)

            try:
                async with asyncio.timeout(self.retry.call_timeout_s):
                    async with httpx2.AsyncClient(
                            headers={"Authorization": f"Bearer {self._token}"}, transport=self._transport,
                            timeout=self.retry.call_timeout_s, event_hooks={"response": [note_status]}) as http:
                        async with Client(streamable_http_client(self.url, http_client=http)) as client:
                            return await action(client)
            except (Exception, BaseExceptionGroup) as error:
                failure = _classify(_leaves(error), statuses[-1] if statuses else None)
                if not failure.transient:
                    raise WorldError(f"{label}: {failure.text}") from None
                last = failure.text
                if not repeatable():
                    raise WorldOutcomeUnknown(
                        f"{label}: it may have been carried out, so it cannot be repeated: {last}") from None
            if attempt < self.retry.attempts:
                log.warning("%s: attempt %d of %d failed (%s)", label, attempt, self.retry.attempts, last)
                await asyncio.sleep(self.retry.delay(attempt))
        raise WorldUnavailable(f"{label}: gave up after {self.retry.attempts} attempts: {last}")


class _Refused(Exception):
    """The service reported a temporary problem. That does not say whether it did the work."""


class _Rejected(Exception):
    """The service answered with a lasting error."""


def _opened(answer: Any, transient: re.Pattern[str]) -> Any:
    """The service's own answer inside the world's envelope {ok, data: {status, response}, error}, as the runs of 16 December
    showed it. Answers without this envelope pass as they are. A failure inside it is never a success, whatever `ok` says."""
    if not (isinstance(answer, dict) and type(answer.get("ok")) is bool and {"data", "error"} & answer.keys()):
        return answer
    data, error = answer.get("data"), answer.get("error")
    wrapped = isinstance(data, dict) and "response" in data
    inner = data["response"] if wrapped else data
    status = data.get("status", "ok") if wrapped else "ok"
    if answer["ok"] and not error and status == "ok":
        return inner
    error = error or (inner if isinstance(inner, dict) and (inner.get("code") or inner.get("error")) else None) or {"code": status}
    code = error.get("code") or error.get("error") or error.get("status") if isinstance(error, dict) else error
    text = json.dumps(error, ensure_ascii=False)
    if transient.search(text) or code in TRANSIENT_CODES or status in TRANSIENT_CODES:
        raise _Refused(text[:300])
    raise _Rejected(json.dumps({"code": str(code if code and code != "ok" else "refused")[:60], "message": text[:200]}, ensure_ascii=False))


@dataclass(frozen=True)
class _Failure:
    text: str
    transient: bool


def _leaves(error: BaseException) -> list[BaseException]:
    """The SDK wraps errors in nested groups; look at what is inside."""
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _classify(errors: list[BaseException], status: int | None) -> _Failure:
    for error in errors:
        if isinstance(error, _Rejected):
            return _Failure(str(error), transient=False)
        if isinstance(error, _Refused):
            return _Failure(str(error), transient=True)
    if status is not None and status >= 400:
        return _Failure(f"HTTP {status}", status in RETRY_STATUS)
    for error in errors:
        if isinstance(error, httpx2.ConnectError):
            return _Failure("connection failed", transient=True)
        if isinstance(error, (httpx2.TransportError, TimeoutError)):
            return _Failure(type(error).__name__, transient=True)
    return _Failure(f"{type(errors[0]).__name__}: {str(errors[0])[:200]}", transient=False)
