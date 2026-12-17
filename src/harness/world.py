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
from typing import Any, Literal, NoReturn

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from .models import watch_dispatch
from .store import CredentialStore, RunStopped, Store, digest

log = logging.getLogger(__name__)
Role = Literal["factory", "app"]
Effect = Literal["read", "service", "control"]  # what a call does: nothing, a change with a key, or a step of the order
RETRY_STATUS = {429, 502, 503, 504}
# How the world reports an outage inside a tool result is not published yet, so this is a setting.
# Control operations by name; none takes a key. `view` reads, `practice_reset` always leads to the same state, and the
# contract calls `mark_build_complete` idempotent per run. It promises nothing for the others, so they are sent once.
CONTROL_REPEATABLE = frozenset({"view", "practice_reset", "mark_build_complete"})
CONTROL_ONCE = frozenset({"ask_person", "report_change_live"})
CONTROL_STEPS = frozenset({"practice_reset", "mark_build_complete", "report_change_live"})  # an acknowledgement may carry no data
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

    uncertain = False  # True: refused now, but an earlier attempt of the same call got no clear answer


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

    def saved(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        """The stored answer {"value": ...} of an operation that was confirmed, without sending anything."""
        row = self.store.one("SELECT result_json FROM business_actions WHERE product_id=? AND idempotency_key=? AND state='done'",
                             self.product_id, f"control:{self.order_id}:{digest([tool, arguments])}")
        return json.loads(row["result_json"]) if row else None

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
                 reads: Set[str] = frozenset(), operations: OperationLog | None = None, open_envelope: bool = True,
                 stopped: Callable[[], str | None] = lambda: None):
        """`reads` names services that were checked to change nothing, for a world that does not mark them itself."""
        if not url or not token:
            raise ValueError(f"the {role} client needs the world address and its own token")
        self.url, self.role, self.retry, self.transient = url, role, retry, transient
        self._token, self._transport = token, transport
        self.reads, self._operations = frozenset(reads), operations
        self.open_envelope = open_envelope  # the interim mode opens it itself and stays as it ran on 16 December
        self._stopped = stopped  # the kill switch: asked before every attempt, also after a wait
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
        if options.get("open_envelope", True):  # not the interim mode, which follows its own stop
            options = {"stopped": lambda: store.stopped(order["run_id"])} | options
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
            self._schemas = await self._with_retry("tools/list", read, repeatable=lambda: True, held=self.role == "factory")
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

        effect: Effect = "service" if takes_key else "control" if tool in CONTROL_STEPS else "read"
        sent = earlier = False  # did this attempt, or one before it, leave?
        held = self.role == "factory" or effect != "read"  # an app may still read while its run is stopped, but it changes nothing

        async def send(client: Client):
            nonlocal sent, earlier
            earlier, sent = sent, True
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
                if effect != "read" and self.open_envelope:
                    _fail(data, "error", self.transient, effect)
                raise _Rejected(text[:300])
            return _opened(data, self.transient, effect) if self.open_envelope else data

        # A failure before sending, such as no connection, is known to have changed nothing.
        async def perform():
            nonlocal sent
            try:
                return await self._with_retry(tool, send, repeatable=lambda: not once or not sent, changed=lambda: sent and effect != "read", held=held)
            except RunStopped as halt:
                sent = earlier if halt.dispatching else sent
                halt.sent = sent  # an earlier attempt of the same call may have arrived
                raise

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

    def _may_send(self, label: str, dispatching: bool = False) -> None:
        if reason := self._stopped():
            halt = RunStopped(f"{label} was not sent: the run is stopped: {reason}")
            halt.dispatching = dispatching
            raise halt

    async def _with_retry(self, label: str, action, *, repeatable: Callable[[], bool], changed: Callable[[], bool] = lambda: False,
                          held: bool = False) -> Any:
        """`changed`: the call may have changed something by now, so only a clear refusal may be reported as one."""
        last, uncertain = "", False
        for attempt in range(1, self.retry.attempts + 1):
            if held:
                self._may_send(label)
            statuses: list[int] = []
            halted: list[RunStopped] = []

            async def may_leave(request: httpx2.Request) -> None:
                """The last moment before the bytes leave. The SDK opens its session beside the call, so a check any earlier can miss a stop."""
                if held and re.search(rb'"method"\s*:\s*"tools/', request.content if request.method == "POST" else b""):
                    def may_go() -> None:
                        try:
                            self._may_send(label, dispatching=True)
                        except RunStopped as error:
                            halted.append(error)
                            raise
                    watch_dispatch(request, may_go)

            async def note_status(response: httpx2.Response) -> None:
                # The SDK turns every failed answer into the same internal error, so keep the real status here.
                if response.request.method == "POST":  # closing a session says nothing about the call
                    statuses.append(response.status_code)

            try:
                async with asyncio.timeout(self.retry.call_timeout_s):
                    async with httpx2.AsyncClient(
                            headers={"Authorization": f"Bearer {self._token}"}, transport=self._transport,
                            timeout=self.retry.call_timeout_s, event_hooks={"request": [may_leave], "response": [note_status]}) as http:
                        async with Client(streamable_http_client(self.url, http_client=http)) as client:
                            return await action(client)
            except (Exception, BaseExceptionGroup) as error:
                if halted:  # the SDK reports it as an error of its own
                    raise halted[0] from None
                failure = _classify(_leaves(error), statuses[-1] if statuses else None)
                if not failure.transient:
                    if changed() and not failure.definite:
                        raise WorldOutcomeUnknown(f"{label}: the answer does not show whether it was done: {failure.text}") from None
                    refusal = WorldError(f"{label}: {failure.text}")
                    refusal.uncertain = uncertain
                    raise refusal from None
                last, uncertain = failure.text, uncertain or changed()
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


def _opened(answer: Any, transient: re.Pattern[str], effect: Effect = "read") -> Any:
    """The service's own answer inside the world's envelope {ok, data: {status, response}, error}, as the runs of 16 December
    showed it. Answers without this envelope pass as they are. A failure inside it is never a success, whatever `ok` says.

    For a call that changes something, only a clear yes is a success and only a clear no is a refusal. Everything else, such as an empty
    answer or an error without a readable code, leaves open whether it was done (_Unconfirmed)."""
    value, confirmed = answer, False
    if isinstance(answer, dict) and "ok" in answer and {"data", "error"} & answer.keys():
        if type(answer["ok"]) is not bool:
            if effect == "read":
                return answer
            raise _Unconfirmed(f"unreadable answer: {json.dumps(answer, ensure_ascii=False)[:200]}")
        data, error = answer.get("data"), answer.get("error")
        wrapped = isinstance(data, dict) and "response" in data
        value = data["response"] if wrapped else data
        status = data.get("status", "ok") if wrapped else "ok"
        if not answer["ok"] or error or status != "ok":
            _fail(error or (value if _names_error(value) else None) or {"code": status}, status, transient, effect)
        confirmed = True
    if isinstance(value, dict):
        told = value.get("error") or value.get("errors")
        if value.get("ok") is False or (effect != "read" and value.get("success") is False) or told and (
                effect != "read" or value.keys() <= {"ok", "error", "errors", "code", "message", "status", "detail", "details"}):
            _fail(value if _names_error(value) else {"code": "ok"}, "ok", transient, effect)
        if effect != "read" and "data" not in value and value.get("status") in FAILED:
            _fail({"code": value["status"]} if not value.get("code") else value, value["status"], transient, effect)
    if effect == "read":
        return value
    if effect == "control" and confirmed:
        return {"ok": True} if value is None else value
    if value is None or value is False or value == "" or value == [] or value == {} and not confirmed:
        raise _Unconfirmed("the answer is empty, so nothing confirms the change")
    return value


FAILED = ("error", "failed", "unavailable", "timeout")  # in a service's own answer to a change
_UNSURE = re.compile(r"internal|unexpected|unknown error|pending|processing|in[ _]progress|queued|idempoten|^\W*(ok|error|failed|failure|null|none)\W*$", re.I)


def _names_error(value: Any) -> bool:
    return isinstance(value, dict) and bool(value.get("code") or value.get("error") or value.get("errors"))


def _fail(error: Any, status: Any, transient: re.Pattern[str], effect: Effect) -> NoReturn:
    """Temporary, a clear no, or unclear. An error code can have any type, so nothing here may rely on it being a text."""
    inner, code = error, error
    for _ in range(3):  # {"error": {"code": "x"}} and similar
        if isinstance(code, dict):
            inner, code = code, code.get("code") or code.get("error") or code.get("errors") or code.get("status")
    text = json.dumps(error, ensure_ascii=False, default=str)
    if transient.search(text) or any(isinstance(c, str) and c.lower() in TRANSIENT_CODES for c in (code, status)):
        raise _Refused(text[:300])
    clear = (isinstance(code, str) and len(code.strip()) > 1 and re.match(r"[A-Za-z]", code.strip()) and not _UNSURE.search(code)
             or type(code) is int and 400 <= code < 500 and code not in (408, 409, 425, 429))
    if not clear and effect != "read":
        raise _Unconfirmed(f"unclear error: {text[:250]}")
    message = inner.get("message") if isinstance(inner, dict) else None
    raise _Rejected(json.dumps({"code": re.split(r"[\s:]", str(code).strip())[0][:60] if clear else "refused",
                                "message": str(message or text)[:200]}, ensure_ascii=False))


class _Unconfirmed(Exception):
    """The call arrived, but the answer does not show whether the service did the work."""


@dataclass(frozen=True)
class _Failure:
    text: str
    transient: bool
    definite: bool = False  # a clear no: nothing was changed


def _leaves(error: BaseException) -> list[BaseException]:
    """The SDK wraps errors in nested groups; look at what is inside."""
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _classify(errors: list[BaseException], status: int | None) -> _Failure:
    for error in errors:
        if isinstance(error, _Rejected):
            return _Failure(str(error), transient=False, definite=True)
        if isinstance(error, (_Refused, _Unconfirmed)):
            return _Failure(str(error), transient=True)
    if status is not None and status >= 400:
        return _Failure(f"HTTP {status}", status in RETRY_STATUS or status >= 500, definite=status < 500 and status != 408)
    for error in errors:
        if isinstance(error, httpx2.ConnectError):
            return _Failure("connection failed", transient=True)
        if isinstance(error, (httpx2.TransportError, TimeoutError)):
            return _Failure(type(error).__name__, transient=True)
    refused = any(getattr(e, "code", None) in (-32600, -32601, -32602) for e in errors)  # JSON-RPC: the request itself was not accepted
    return _Failure(f"{type(errors[0]).__name__}: {str(errors[0])[:200]}", transient=False, definite=refused)
