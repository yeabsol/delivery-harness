"""The only way from a generated app to the world, and from the builder to a model.

It listens on 127.0.0.1. A caller is known by a token that the harness made for that one process. Behind the app's
address stands either the client's live services or a stand-in (see checks.py); the rules here are the same for both:

* a change needs a business name (`once`); the same name acts once, whichever version or request asks
* an amount above the approval limit needs a recorded approval that covers it and was not used for anything else
* nothing changes after the kill switch
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import jsonschema
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .consent import Denied, case_of, covers, exempt, make_record, payment_records, reserve, shown, terms, unknown_to, within_limit
from .mold import Guard
from .models import ModelError
from .payments import confirm, makes_payment, moves_money, payment_amount_fields, positive_amount, proof
from .redact import register_secret
from .routing import For, Router
from .store import KeyReuseError, RunStopped, Store, digest
from .timeutil import utc_now_iso
from .world import CONTROL_ONCE, CONTROL_REPEATABLE, WorldClient, WorldError, WorldOutcomeUnknown, WorldUnavailable

log = logging.getLogger(__name__)


class Refusal(Exception):
    """A lasting "no". Nothing was changed."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class NotNow(Exception):
    """A temporary failure. The same call may be made again."""


class World(Protocol):
    """The services behind one app instance."""

    async def schemas(self) -> dict[str, dict[str, Any]]: ...
    async def look(self, tool: str, arguments: dict[str, Any]) -> Any: ...
    async def act(self, tool: str, arguments: dict[str, Any], key: str) -> Any: ...
    async def read(self, text: str, about: Any, call: For) -> dict[str, Any]: ...


class LiveWorld:
    """The client's services, through the world client of one order and role."""

    def __init__(self, client: WorldClient, reader):
        self.client, self._reader = client, reader

    async def schemas(self):
        return await self.client.tools()

    async def look(self, tool, arguments):
        return await self._send(tool, arguments, None)

    async def act(self, tool, arguments, key):
        return await self._send(tool, arguments, key)

    async def _send(self, tool, arguments, key):
        try:
            return await self.client.call(tool, arguments, idempotency_key=key)
        except RunStopped as error:
            later = NotNow(str(error))
            later.unsent = not getattr(error, "sent", False)
            raise later from None
        except WorldUnavailable as error:
            raise NotNow(str(error)) from None
        except WorldOutcomeUnknown as error:  # the key makes the repeat safe
            raise NotNow(str(error)) from None
        except WorldError as error:
            refusal = Refusal(refusal_code(str(error)), str(error))
            refusal.uncertain = error.uncertain
            raise refusal from None

    async def read(self, text, about, call):
        return await self._reader(text, about, call)


def refusal_code(text: str) -> str:
    """The short reason in a service's error, such as out_of_stock."""
    body = text.partition(": ")[2] or text
    try:
        data = json.loads(body)
        found = data.get("error", data) if isinstance(data, dict) else data
        return str(found.get("code") or found.get("error") or "refused") if isinstance(found, dict) else str(found)
    except ValueError:
        return body.split(":")[0].strip().split(" ")[0] or "refused"


def takes_key(schema: dict[str, Any]) -> bool:
    return "idempotency_key" in (schema["input_schema"].get("properties") or {})


@dataclass(frozen=True)
class ApprovalGroup:
    """One internally planned payment with fixed amounts and distinct business keys."""

    key: str
    amounts: dict[str, int]


@dataclass
class Instance:
    """One running version of one product, as the gateway knows it."""

    product_id: str
    version: str
    world: World | None
    guards: list[Guard]
    store: Store | None  # the harness's own, or a throwaway one for the stand-in world
    run_id: str | None = None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    effects_until: float | None = None
    approval_group: ApprovalGroup | None = None
    proves_payments: bool = True  # False: the closed interim mode, which follows its approvals and settlements itself
    free: frozenset[str] | None = None  # tools that move money and that a confirmed rule lets through without an approval
    ticket_payments_only: bool = False  # ticket worlds cannot originate payments from other events
    keeps: frozenset[str] | None = None  # versions whose open cases keep their own approval terms; None: all of them


class Gateway:
    def __init__(self, router: Router, port: int = 0):
        self.router, self.port = router, port
        self._apps: dict[str, Instance] = {}
        self._builders: dict[str, tuple[str, For]] = {}
        self._locks: dict[tuple[int, str], asyncio.Lock] = defaultdict(asyncio.Lock)
        self.app = Starlette(routes=[
            Route("/app/{action}", self._app_call, methods=["POST"]),
            Route("/builder/v1/chat/completions", self._builder_call, methods=["POST"])])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @asynccontextmanager
    async def serving(self):
        server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_config=None,
                                               access_log=False, server_header=False, timeout_graceful_shutdown=2))
        task = asyncio.create_task(server.serve())
        try:
            while not server.started:
                if task.done():
                    task.result()
                    raise RuntimeError("the gateway did not start")
                await asyncio.sleep(0.02)
            self.port = server.servers[0].sockets[0].getsockname()[1]
            yield self
        finally:
            server.should_exit = True
            await task

    # --- who may call ---------------------------------------------------------------------------
    def admit(self, instance: Instance) -> str:
        register_secret(instance.token)
        self._apps[instance.token] = instance
        return instance.token

    def dismiss(self, token: str) -> None:
        self._apps.pop(token, None)
        self._builders.pop(token, None)

    def admit_builder(self, stage: str, call: For) -> str:
        token = secrets.token_urlsafe(32)
        register_secret(token)
        self._builders[token] = (stage, call)
        return token

    @staticmethod
    def _token(request: Request) -> str:
        return request.headers.get("authorization", "").removeprefix("Bearer ")

    # --- apps -----------------------------------------------------------------------------------------
    async def _app_call(self, request: Request) -> JSONResponse:
        instance = self._apps.get(self._token(request))
        if instance is None:
            return JSONResponse({"code": "unknown_app"}, 401)
        action, request_id = request.path_params["action"], request.headers.get("x-request-id", "")
        try:
            body = await request.json()
            result = await self.perform(instance, action, body, request_id)
            return JSONResponse({"result": result})
        except Refusal as error:
            return JSONResponse({"code": error.code, "message": error.message}, 409)
        except (NotNow, RunStopped, ModelError) as error:
            return JSONResponse({"message": str(error)}, 503)
        except Exception as error:
            log.exception("gateway call %s failed", action)
            return JSONResponse({"message": f"internal error: {type(error).__name__}"}, 503)

    async def perform(self, instance: Instance, action: str, body: dict[str, Any], request_id: str) -> Any:
        if action == "remember":
            if str(body["key"]).startswith("_"):
                raise Refusal("reserved_name", "names that begin with _ belong to the harness")
            instance.store.put_state(instance.product_id, str(body["key"]), body["value"], instance.version)
            return None
        if action == "recall":
            return instance.store.get_state(instance.product_id, str(body["key"]))
        if action == "read":
            found = await instance.world.read(text := str(body["text"] or ""), body.get("about"), For(instance.run_id, instance.product_id, None, request_id))
            if request_id and instance.proves_payments and isinstance(found, dict):  # a number in a message leads to its record
                instance.store.put_state(instance.product_id, f"_read/{request_id}/{digest([text, body.get('about')])}", {"text": text, "found": found}, "harness")
            return found
        if action not in ("look", "act"):
            raise Refusal("unknown_action", action)
        tool, arguments = str(body["tool"]), {k: v for k, v in body["arguments"].items() if v is not None}
        key = f"{instance.product_id}/{tool}/{body.get('once')}" if action == "act" else None
        started = time.monotonic()
        outcome, detail = "ok", ""
        try:
            if action == "look":
                return await self._look(instance, tool, arguments, request_id)
            result, outcome = await self._act(instance, tool, arguments, key, body, request_id)
            return result
        except Refusal as error:
            outcome, detail = "refused", str(error)
            raise
        except asyncio.CancelledError:
            outcome, detail = "timeout", "the caller's time budget ended first"
            raise
        except Exception as error:
            outcome, detail = "unavailable", str(error)
            raise
        finally:
            instance.store.add_service_call(
                at=utc_now_iso(), run_id=instance.run_id, product_id=instance.product_id, version=instance.version,
                request_id=request_id, tool=tool, idempotency_key=key, arguments_json=json.dumps(arguments),
                outcome=outcome, detail=detail[:500], latency_ms=round((time.monotonic() - started) * 1000))

    async def _schema(self, instance: Instance, tool: str, arguments: dict[str, Any], key: str | None) -> None:
        schemas = await instance.world.schemas()
        if tool not in schemas or tool in CONTROL_ONCE | CONTROL_REPEATABLE:
            raise Refusal("unknown_tool", tool)
        if takes_key(schemas[tool]) != (key is not None):
            raise Refusal("wrong_call", f"{tool} {'changes something: use act()' if key is None else 'only reads: use look()'}")
        try:
            jsonschema.validate(arguments | ({"idempotency_key": key} if key else {}), schemas[tool]["input_schema"])
        except jsonschema.ValidationError as error:
            raise Refusal("invalid_arguments", f"{tool}: {error.message[:300]}") from None

    async def _look(self, instance: Instance, tool: str, arguments: dict[str, Any], request_id: str) -> Any:
        """An event that runs again after its payment was sent sees what it saw the first time. Otherwise it would read its own payment
        in the record, find nothing left to pay, and never ask about the open one again."""
        await self._schema(instance, tool, arguments, None)
        if not (request_id and instance.proves_payments):
            return await instance.world.look(tool, arguments)
        store, seen = instance.store, f"_look/{request_id}/{digest([tool, arguments])}"
        if (first := store.get_state(instance.product_id, seen)) is not None:
            schemas = await instance.world.schemas()
            if any(makes_payment(a["action"], schemas.get(a["action"])) for a in store.sent_actions(instance.product_id, request_id)):
                return first["value"]
        found = await instance.world.look(tool, arguments)
        store.put_state(instance.product_id, seen, {"value": found, "tool": tool, "arguments": arguments}, instance.version)
        return found

    async def _act(self, instance, tool, arguments, key, body, request_id) -> tuple[Any, str]:
        store = instance.store
        if not body.get("once"):
            raise Refusal("needs_once", f"{tool} changes something and needs a name for the action")
        await self._schema(instance, tool, arguments, key)
        async with self._locks[id(store), key]:
            try:
                known = store.begin_action(instance.product_id, key, tool, arguments)
            except KeyReuseError:
                # The first action stands. Doing it again with another amount could pay twice.
                first = store.one("SELECT state, result_json FROM business_actions WHERE product_id=? AND idempotency_key=?",
                                       instance.product_id, key)
                log.warning("%s: the name %s was used again with other arguments; the first action stands", tool, key)
                if first["state"] != "done" and first["result_json"]:  # accepted, and settled later
                    return json.loads(first["result_json"])["value"] | {"payment_confirmed": False}, "conflict"
                if first["state"] != "done":
                    raise NotNow("the first action under this name is not finished") from None
                return _answer(json.loads(first["result_json"])), "conflict"
            if known["status"] == "done":
                return _answer(known["result"]), "repeated"
            accepted = known["result"] is not None  # the service took it before, but had not completed it
            sent = known["status"] == "started"  # an earlier attempt may have reached the service
            try:
                left = instance.effects_until - time.time() if instance.effects_until is not None else None
                if left is not None and left <= 0:
                    if sent:
                        raise Refusal("effect_unconfirmed", "The keyed action has no confirmed result and its deadline passed")
                    raise Refusal("deadline_passed", "No action was sent on this attempt")
                if reason := store.stopped(instance.run_id):
                    raise NotNow(f"the run is stopped: {reason}")
                schemas = await instance.world.schemas()
                declared = {g.amount_field for g in instance.guards if g.tool == tool and g.amount_field}
                for field in sorted(payment_amount_fields(tool, schemas.get(tool), declared)):
                    if not positive_amount(arguments.get(field)):
                        raise Refusal("invalid_arguments", f"{tool} requires a positive amount in {field}")
                await self._approved(instance, tool, arguments, body.get("approval_id"), key, request_id)
                record = self._record(instance, tool, arguments, body.get("approves"), request_id, schemas)
                try:
                    told = shown(arguments, record, tool, schemas) if record else arguments
                except Denied as error:
                    raise Refusal(error.code, error.message) from None
                if reason := store.stopped(instance.run_id):  # again: checking the approval can ask other services and take time
                    raise NotNow(f"the run is stopped: {reason}")
                sent = True
                try:
                    async with asyncio.timeout(left):
                        result = await instance.world.act(tool, told, key)
                except TimeoutError as error:
                    if left is None:
                        raise
                    raise NotNow("The action deadline elapsed; the keyed outcome may still be pending") from error
                if result is None:  # kept as started: the same key is sent again, or a person looks
                    raise NotNow(f"{tool} gave no confirmation")
                event = None
                if instance.proves_payments:
                    pending, event = await self._unproven(instance, tool, arguments, key, result)
                    if pending is not None:
                        return pending, "repeated" if accepted else "pending"
            except Refusal as error:
                if known["status"] == "new" and not getattr(error, "uncertain", False):
                    store.forget_action(instance.product_id, key)
                raise
            except NotNow as error:
                if not sent or known["status"] == "new" and getattr(error, "unsent", False):
                    store.forget_action(instance.product_id, key)
                raise
            if self._asks(instance, tool) and (found := approval_id_in(result)):  # first, so a crash cannot lose what the approval is for
                store.add_approval(instance.product_id, found, instance.run_id, told, record)
            stored = {"value": result} | ({"settlement": event} if event else {})
            store.finish_action(instance.product_id, key, stored)
            return _answer(stored), "repeated" if accepted else "ok"

    @staticmethod
    def _asks(instance: Instance, tool: str) -> bool:
        return any(g.approval_tool == tool for g in instance.guards)

    def _record(self, instance: Instance, tool: str, arguments: dict[str, Any], approves: Any, request_id: str,
                tools: dict[str, Any]) -> dict[str, Any] | None:
        if not instance.proves_payments or not self._asks(instance, tool):
            return None
        try:
            return make_record(instance, tool, arguments, approves, request_id, lambda name, once: f"{instance.product_id}/{name}/{once}", tools)
        except Denied as error:
            raise Refusal(error.code, error.message) from None

    @staticmethod
    async def _unproven(instance: Instance, tool: str, arguments: dict[str, Any], key: str, result: Any) -> tuple[dict[str, Any] | None, Any]:
        """(None, the settlement event if one proved it) if the payment is proven, or if the tool pays nothing. A payment that the service accepted and settles later stays
        open in our records and is handed to the app as not confirmed. An answer that proves nothing is no result at all."""
        schema = (await instance.world.schemas()).get(tool) or {}
        if Gateway._asks(instance, tool) or not (
                makes_payment(tool, schema) or any(g.tool == tool and g.amount_field for g in instance.guards)):
            return None, None
        about = str(schema.get("description") or "")
        shown = proof(result, arguments, tool, about)
        if shown in ("done", "pending"):
            proven, event = confirm(instance.store, instance.product_id, key, result, arguments, tool, about)
            if proven:
                return None, event
            if shown == "done":
                shown = "unclear"  # the service's id belongs to another payment of ours
        if shown == "refused":
            raise Refusal("payment_refused", f"{tool}: {json.dumps(result, ensure_ascii=False)[:200]}")
        if shown == "unclear":
            log.warning("%s: the answer does not prove the payment %s; it is asked again with the same key", tool, key)
            raise NotNow(f"{tool}: the answer does not show whether the payment was made")
        instance.store.note_answer(instance.product_id, key, {"value": result})
        return result | {"payment_confirmed": False}, None

    async def _approved(self, instance: Instance, tool: str, arguments: dict[str, Any], approval_id: str | None, key: str, request_id: str) -> None:
        if not instance.proves_payments:
            return self._approved_interim(instance, tool, arguments, approval_id, key)
        case = case_of(instance.store, instance.product_id, request_id)
        schema = (await instance.world.schemas()).get(tool)
        if not moves_money(tool, schema) and not any(g.tool == tool for g in [*instance.guards, *terms(instance, case, key)[1]]):
            return
        try:  # first what the payment is for, then whose case that is, and only then which policy counts
            records, _ = payment_records(instance, request_id, arguments, schema)
        except Denied as error:
            raise Refusal(error.code, error.message) from None
        versions, guards = terms(instance, case, key, records)
        version, mine = "+".join(versions), [g for g in guards if g.tool == tool]
        if old := unknown_to(instance, versions, tool):
            raise Refusal("not_in_policy", f"this case was opened under version {old}, whose policy does not allow {tool}; a person has to take it")
        free = []
        for guard in (g for g in mine if g.unless):
            try:
                if await exempt(instance, guard, arguments):
                    free.append(guard)
            except Refusal as error:  # no such record, so nothing shows that the condition holds
                log.warning("%s: the condition of an exemption could not be checked: %s", tool, error)
        # From here to the reservation nothing waits, so no other payment of this case can come between.
        event = instance.store.get_state(instance.product_id, f"_event/{request_id}") or {}
        continuation = event.get("kind") == "approval.decided"
        if continuation and (not approval_id or approval_id != event.get("approval") or not any(g.approval_tool for g in mine)):
            raise Refusal("approval_required", "The decision may continue only its own approved payment.")
        for guard in (g for g in mine if continuation or g not in free and not within_limit(instance, g, case, arguments, key)):
            if guard.approval_tool is None:
                raise Refusal("approval_required", f"{tool} needs an approval that no service can give; a person has to take the case")
            try:
                covers(instance, guard, version, case, approval_id, arguments, key)
            except Denied as error:
                limit = "its terms are not settled" if guard.limit is None else f"the limit is {guard.limit}" + (f" for each {guard.per}" if guard.per else "")
                raise Refusal(error.code, f"{error.message} ({limit})") from None
            if not instance.store.use_approval(instance.product_id, str(approval_id), key):
                raise Refusal("approval_used", "this approval was already used for another action")
        reserve(instance, mine, case, tool, arguments, key)

    @staticmethod
    def _approved_interim(instance: Instance, tool: str, arguments: dict[str, Any], approval_id: str | None, key: str) -> None:
        for guard in (g for g in instance.guards if g.tool == tool):
            amount = arguments.get(guard.amount_field) if guard.amount_field else None
            if guard.amount_field and (not isinstance(amount, (int, float)) or isinstance(amount, bool) or not math.isfinite(amount)):
                raise Refusal("approval_required", f"{tool} has no readable {guard.amount_field}")
            approval_key = key
            if (group := instance.approval_group) and key in group.amounts:
                if amount != group.amounts[key]:
                    raise Refusal("approval_required", "The payment differs from the approved split")
                amount = sum(group.amounts.values())
                approval_key = group.key
            if guard.limit is not None and amount is not None and amount <= guard.limit:
                continue
            if guard.approval_tool is None:
                raise Refusal("approval_required", f"{tool} needs an approval that no service can give; a person has to take the case")
            row = instance.store.approval(instance.product_id, str(approval_id)) if approval_id else None
            if not row or row["decision"] != "approved":
                raise Refusal("approval_required", f"{guard.amount_field} {amount} is above {guard.limit} and has no approval"
                              if guard.limit is not None else f"every use of {tool} needs an approval, because its terms are not settled")
            if amount is not None and guard.approval_amount_field:
                asked = json.loads(row["request_json"]).get(guard.approval_amount_field)
                if not isinstance(asked, (int, float)) or isinstance(asked, bool) or not amount <= asked:
                    raise Refusal("approval_required", f"{amount} is more than the approved {asked}")
            if not instance.store.use_approval(instance.product_id, str(approval_id), approval_key):
                raise Refusal("approval_used", "this approval was already used for another action")

    # --- builder --------------------------------------------------------------------------------------------
    async def _builder_call(self, request: Request) -> JSONResponse:
        """An OpenAI-compatible address for the coding harness. It holds no provider key and cannot choose a model."""
        known = self._builders.get(self._token(request))
        if known is None:
            return JSONResponse({"error": {"message": "unknown builder"}}, 401)
        body = await request.json()
        turns = [{"role": t["role"], "content": t["content"] if isinstance(t["content"], str) else
                  "".join(p.get("text", "") for p in t["content"])} for t in body["messages"]]
        try:
            answer = await self.router.complete(known[0], turns, call=known[1], max_tokens=32_000, timeout_s=180, whole=True)
        except (ModelError, RunStopped) as error:
            return JSONResponse({"error": {"message": str(error), "type": "invalid_request_error"}}, 400)
        return JSONResponse({
            "id": "harness", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", ""),
            "choices": [{"index": 0, "finish_reason": "stop" if answer.finish != "length" else "length",
                         "message": {"role": "assistant", "content": answer.text}}],
            "usage": {"prompt_tokens": answer.input_tokens or 0, "completion_tokens": answer.output_tokens or 0,
                      "total_tokens": (answer.input_tokens or 0) + (answer.output_tokens or 0)}})


def _answer(stored: dict[str, Any]) -> Any:
    """What the app sees of a finished action: the service's answer, with the status of the event that settled it. Whether the event came before or
    after the answer makes no difference. The stored answer itself stays as the service gave it."""
    event = stored.get("settlement")
    return stored["value"] | {"status": event.get("status", "settled"), "payment_confirmed": True} if event else stored["value"]


def approval_id_in(result: Any) -> str | None:
    """The id of an approval request in the answer of the service that takes it."""
    if not isinstance(result, dict):
        return None
    for name in ("approval_id", "id", "request_id"):
        if isinstance(result.get(name), str):
            return result[name]
    return next((found for value in result.values() if isinstance(value, dict) and (found := approval_id_in(value))), None)
