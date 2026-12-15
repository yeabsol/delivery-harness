"""Factory contract v1, from the guide published on 15 December 2026.

Unknown fields are therefore accepted and
kept (`extra="allow"`), never rejected and never interpreted.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

CONTRACT_VERSION = "1"
MAX_SUMMARY = 2000
OrderState = Literal["queued", "discovering", "building", "testing", "deploying", "live", "failed"]
DeliveryStatus = Literal["handled", "deferred", "rejected"]


class _Input(BaseModel):
    model_config = ConfigDict(extra="allow")

    def unknown_fields(self) -> list[str]:
        return sorted(self.model_extra or {})


class SubmitOrderInput(_Input):
    order_id: str = Field(min_length=1, max_length=200)
    run_id: str = Field(min_length=1, max_length=200)
    kind: Literal["new_product", "change"]
    product_id: str | None = Field(default=None, description="Required for kind 'change'.")
    client_name: str
    request_text: str
    world: dict[str, Any] = Field(description="mcp_url, factory_token, app_token, webhook_secret, inbound_url, inbound_secret, expires_at.")
    virtual_now: str
    model_gateway: dict[str, Any] | None = None


class OrderStatusInput(_Input):
    order_id: str = Field(min_length=1, max_length=200)


class DeliverInput(_Input):
    product_id: str = Field(min_length=1, max_length=200)
    request_id: str = Field(min_length=1, max_length=200)
    kind: str = Field(min_length=1, max_length=200)
    virtual_now: str
    payload: dict[str, Any]


class DescribeInput(_Input):
    pass


class DescribeOutput(BaseModel):
    contract_version: str = CONTRACT_VERSION
    name: str
    version: str
    repo_url: str
    harnesses: list[str]
    models: list[str]


class SubmitOrderOutput(BaseModel):
    accepted: bool
    product_id: str | None
    message: str


class OrderStatusOutput(BaseModel):
    state: OrderState
    stage: str
    note: str
    release: str | None


class DeliverOutput(BaseModel):
    request_id: str
    status: DeliveryStatus
    served_by_version: str | None
    # Shortened, not refused: by now the app has done its work.
    summary: Annotated[str, BeforeValidator(lambda s: s[:MAX_SUMMARY] if isinstance(s, str) else s)]
