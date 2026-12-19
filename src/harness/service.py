"""What the four front-door tools do, independent of the MCP transport."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

from . import __version__
from .config import Settings
from .contracts import (
    DeliverInput, DeliverOutput, DescribeOutput, OrderStatusInput, OrderStatusOutput, SubmitOrderInput,
    SubmitOrderOutput,
)
from .evidence import Exporter
from .redact import split_secrets
from .store import CredentialStore, Store, StoreError, canonical, digest
from .world import WorldOutcomeUnknown

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
INTERIM_FOLLOW_UP_S = 300


class ContractError(Exception):
    """A call that cannot be answered; reported to the caller as a tool error."""


@dataclass(frozen=True)
class Delivery:
    """One request as the product's app receives it."""

    request: DeliverInput
    release: dict[str, Any]
    duplicate_event: bool


class Dispatcher(Protocol):
    """Passes a delivery to one running version of a product: see apps.py."""

    async def dispatch(self, delivery: Delivery) -> DeliverOutput: ...


class OrderProcessor(Protocol):
    """Builds an order in the background: see pipeline.py."""

    async def process(self, order_id: str) -> None: ...


class NoPipeline:
    """For a harness without models or a Git home. Keeps orders queued and never pretends that something was built."""

    def __init__(self, store: Store):
        self.store = store

    async def process(self, order_id: str) -> None:
        self.store.set_order_state(order_id, "queued", "awaiting_pipeline", "No build pipeline is configured.")


def _event_id(request: DeliverInput) -> str | None:
    """What happened, whatever request reports it. Only kinds whose identity the contract shows are recognised:
    guessing for the others could drop real work, such as tomorrow's daily summary."""
    payload = request.payload
    found = {"ticket.created": [payload.get("ticket_id")],
             # The same decision can come as a delivery and as a webhook, so the approval counts, not the message.
             "approval.decided": [payload.get("approval_id"), payload.get("decision")],
             "refund.settled": [payload.get("refund_id")],
             "schedule.packing_report": [payload.get("job"), payload.get("week")]}.get(request.kind, [])
    if found and all(isinstance(part, str) and part for part in found):
        return canonical([request.kind, *found])
    if isinstance(payload.get("event_id"), str) and payload["event_id"]:
        return payload["event_id"]
    return None


class FrontDoorService:
    def __init__(self, settings: Settings, store: Store, credentials: CredentialStore,
                 dispatcher: Dispatcher | None = None, processor: OrderProcessor | None = None,
                 harnesses: list[str] | None = None, models: list[str] | None = None):
        self.settings, self.store, self.credentials = settings, store, credentials
        self.exporter = Exporter(store, settings.workdir / "evidence")
        self.dispatcher = dispatcher
        self.processor = processor or NoPipeline(store)
        self.harnesses, self.models = harnesses or [], models or []
        self._inflight: dict[tuple[str, str], asyncio.Task] = {}
        self._orders: set[asyncio.Task] = set()
        self._wake = asyncio.Event()

    # --- tools -------------------------------------------------------------------------
    def describe(self) -> DescribeOutput:
        return DescribeOutput(name=self.settings.name, version=__version__, repo_url=self.settings.repo_url,
                              harnesses=self.harnesses, models=self.models)

    def submit_order(self, order: SubmitOrderInput) -> SubmitOrderOutput:
        if order.kind == "change" and not order.product_id:
            return SubmitOrderOutput(accepted=False, product_id=None, message="A change needs a product_id.")
        public, secrets = split_secrets(order.model_dump())
        known = self.store.order(order.order_id)
        if known is None:
            # Saved first: an accepted order must never be missing its tokens after a crash. Nothing here awaits,
            # so no other order comes between saving the tokens and storing the order.
            self.credentials.save(order.order_id, secrets)
        try:
            row, created = self.store.create_order(
                order_id=order.order_id, run_id=order.run_id, kind=order.kind, product_id=order.product_id,
                client_name=order.client_name, request_text=order.request_text, public=public,
                virtual_now=order.virtual_now, input_hash=digest(public))
        except Exception as error:
            if self.store.order(order.order_id) is None:  # not accepted, so its tokens go too
                self.credentials.delete(order.order_id)
            if not isinstance(error, StoreError):
                raise
            return SubmitOrderOutput(accepted=False, product_id=order.product_id, message=str(error))
        if created:
            log.info("order %s accepted for product %s", order.order_id, row["product_id"])
            if order.unknown_fields():
                log.info("order %s has fields outside the published contract: %s", order.order_id, order.unknown_fields())
            self._wake.set()
        elif row["input_hash"] != digest(public):
            log.warning("order %s was repeated with different content; the first one stands", order.order_id)
        return SubmitOrderOutput(**json.loads(row["response_json"]))

    def order_status(self, query: OrderStatusInput) -> OrderStatusOutput:
        order = self.store.order(query.order_id)
        if order is None:
            raise ContractError(f"unknown order_id {query.order_id!r}")
        row = self.store.release_for_order(query.order_id)
        return OrderStatusOutput(state=order["state"], stage=order["stage"], note=order["note"],
                                 release=row["version"] if row else None)

    async def deliver(self, request: DeliverInput, spent_s: float = 0) -> DeliverOutput:
        # With no time left the work is still stored and started, and the answer is "deferred" at once.
        budget = max(0.0, self.answer_budget_s(request.product_id) - spent_s)
        key = (request.product_id, request.request_id)
        if spent_s >= self.deliver_limit_s(request.product_id) and self.store.delivery(*key) is None:
            # Sim Hours has given up on this call and may send it again. Starting now could act on the world for a
            # request that counts as missed, so nothing is stored and a new call in time is handled as the first one.
            raise ContractError("the deadline had passed before this request could be accepted; nothing was done")
        row, _ = self.store.claim_delivery(
            product_id=request.product_id, request_id=request.request_id, kind=request.kind,
            virtual_now=request.virtual_now, request=request.model_dump(), retry_after_s=budget,
            interim_deadline=(time.time() + self.deliver_limit_s(request.product_id) - spent_s
                              if self.settings.interim_direct else None))
        if row["input_hash"] != digest(request.model_dump()):
            log.warning("request %s was repeated with different content; the first one stands", request.request_id)
        if row["response_json"]:
            return DeliverOutput(**json.loads(row["response_json"]))
        # No await happens between the claim and this lookup, so one task at most serves a request.
        task = self._start_delivery(key, DeliverInput(**json.loads(row["request_json"])))
        await asyncio.wait({task}, timeout=budget)
        stored = self.store.delivery(*key)
        if stored["response_json"]:
            return DeliverOutput(**json.loads(stored["response_json"]))
        # The version working on it, which is no longer the live one if a switch happened meanwhile.
        return DeliverOutput(**self.store.answer_delivery(*key, DeliverOutput(
            request_id=request.request_id, status="deferred", served_by_version=stored["served_by_version"],
            summary="Accepted; work continues from the saved request.").model_dump()))

    def accept_webhook(self, run_id: str, webhook_id: str, kind: str, data: dict[str, Any], at: str) -> None:
        """An event of the world for the app, such as a decision on an approval. Kept and started like a delivery;
        the sender only needs to know that it arrived, and the same webhook id starts nothing twice."""
        product_id = self.store.product_run(run_id)
        if product_id is None:
            raise ContractError(f"no product belongs to run {run_id!r}")
        request = DeliverInput(product_id=product_id, request_id=f"webhook:{webhook_id}", kind=kind, virtual_now=at, payload=data)
        refund_id = data.get("refund_id")
        settlement_key = refund_id if kind == "refund.settled" and isinstance(refund_id, str) and refund_id else None
        row, _ = self.store.claim_delivery(product_id=product_id, request_id=request.request_id, kind=kind, virtual_now=at,
                                           settlement_key=settlement_key,
                                           request=request.model_dump(), retry_after_s=self.answer_budget_s(product_id),
                                           interim_deadline=(time.time() + self.deliver_limit_s(product_id)
                                                             if self.settings.interim_direct else None))
        if row["state"] == "processing":
            self._start_delivery((product_id, row["request_id"]), DeliverInput(**json.loads(row["request_json"])))

    def deliver_limit_s(self, product_id: str) -> float:
        row = self.store.one("SELECT deliver_deadline_s FROM products WHERE product_id=?", product_id)
        return (row or {}).get("deliver_deadline_s") or self.settings.deliver_deadline_s

    def answer_budget_s(self, product_id: str) -> float:
        """Answer before the deadline, leaving room for the network."""
        deadline = self.deliver_limit_s(product_id)
        return max(deadline * 0.8, deadline - 10)

    # --- background work ---------------------------------------------------------------------
    def _start_delivery(self, key: tuple[str, str], request: DeliverInput) -> asyncio.Task:
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.create_task(self._serve(key, request))
            self._inflight[key] = task
            task.add_done_callback(lambda _: self._inflight.pop(key, None))
        return task

    async def _serve(self, key: tuple[str, str], request: DeliverInput) -> None:
        release = self.store.live_release(request.product_id)
        if release is None or self.dispatcher is None:
            self.store.finish_delivery(*key, DeliverOutput(
                request_id=request.request_id, status="rejected", served_by_version=None,
                summary="This product has no live release.").model_dump())
            return
        attempt = self.store.start_delivery_attempt(*key, release["version"])
        try:
            event_id = _event_id(request)
            first = self.store.record_event(request.product_id, event_id, request.request_id) if event_id else True
            result = await self.dispatcher.dispatch(Delivery(request, release, duplicate_event=not first))
            # The router, not the app, states which version served the request.
            result = result.model_copy(update={"request_id": request.request_id, "served_by_version": release["version"]})
            self.store.finish_delivery(*key, result.model_dump())
        except Exception as error:
            log.exception("delivery %s failed on attempt %d", request.request_id, attempt)
            uncertain = isinstance(error, WorldOutcomeUnknown)
            answer = DeliverOutput(
                request_id=request.request_id, status="deferred", served_by_version=release["version"],
                summary="Accepted; the result of one action has to be checked first." if uncertain
                else "Accepted; a temporary problem delayed it.").model_dump()
            if uncertain:  # running it again could act twice
                self.store.fail_delivery(*key, f"outcome unknown: {error}", answer)
            elif self.settings.interim_direct:
                due = self.store.get_state(request.product_id, "interim-deadline/" + request.request_id)
                if not isinstance(due, (int, float)) or time.time() >= due + INTERIM_FOLLOW_UP_S:
                    self.store.fail_delivery(*key, repr(error), answer)
                else:
                    self.store.answer_delivery(*key, answer)
                    self.store.postpone_delivery(*key, min(2 ** min(attempt, 4), 10))
                    self._wake.set()
            elif attempt >= MAX_ATTEMPTS and not getattr(error, "waits", False):  # an unproven payment is never given up
                self.store.fail_delivery(*key, repr(error), answer)
            else:
                if getattr(error, "waits", False):
                    self.store.uncount_attempt("delivery", *key)
                self.store.answer_delivery(*key, answer)

    async def _do_order(self, order_id: str, attempts: int) -> None:
        try:
            await self.processor.process(order_id)
            self.store.settle_work("order", order_id, "done")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("order %s failed on attempt %d", order_id, attempts)
            uncertain = isinstance(error, WorldOutcomeUnknown)  # running it again could act twice
            waits = getattr(error, "waits", False)  # stopped by a person or by the budget: the order goes on when the run does
            final = uncertain or attempts >= MAX_ATTEMPTS and not waits or getattr(error, "final", False)
            delay = getattr(error, "retry_after_s", min(2 ** attempts, 60))
            if waits:
                self.store.uncount_attempt("order", order_id)
            self.store.settle_work("order", order_id, "failed" if final else "waiting", delay_s=delay,
                                   error=f"outcome unknown: {error}" if uncertain else repr(error))
            if waits and (order := self.store.order(order_id))["state"] not in ("live", "failed"):  # visible in order_status
                self.store.set_order_state(order_id, order["state"], order["stage"], "Paused: the run was stopped. It goes on when the run is resumed.")
            if final and self.store.order(order_id)["state"] != "live":
                self.store.set_order_state(order_id, "failed", note="Stopped: the outcome of one operation has to be checked."
                                           if uncertain else str(error) if getattr(error, "final", False)
                                           else "The build stopped after repeated errors.")

    async def run_worker(self, poll_s: float = 1.0) -> None:
        """Carry out pending work, including work left over from before a restart."""
        log.info("recovered after start: %s", self.store.recover())
        self.credentials.keep_only({row["order_id"] for row in self.store.all("SELECT order_id FROM orders")})
        try:
            while True:
                while work := self.store.next_work():
                    if work["kind"] == "order":
                        task = asyncio.create_task(self._do_order(work["ref"], work["attempts"]))
                        self._orders.add(task)
                        task.add_done_callback(self._orders.discard)
                    else:
                        key = tuple(json.loads(work["ref"]))
                        row = self.store.delivery(*key)
                        if row["state"] == "processing":
                            self._start_delivery(key, DeliverInput(**json.loads(row["request_json"])))
                        # Looked at again later; finishing or failing the delivery closes it first.
                        self.store.settle_work("delivery", canonical(list(key)), "waiting",
                                               delay_s=min(2 ** min(work["attempts"], 6), 60))
                self.exporter.export_if_changed()
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), poll_s)
                except TimeoutError:
                    pass
        finally:
            for task in [*self._orders, *self._inflight.values()]:
                task.cancel()
