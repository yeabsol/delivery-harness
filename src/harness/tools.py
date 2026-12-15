"""The four Factory tools, the same for every transport."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from .contracts import DeliverInput, DescribeInput, OrderStatusInput, SubmitOrderInput
from .service import ContractError, FrontDoorService

TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    "describe": (DescribeInput, "What this harness is and which contract version it speaks."),
    "submit_order": (SubmitOrderInput, "Accept an order for a new product or a change; work runs in the background."),
    "order_status": (OrderStatusInput, "Where an order stands."),
    "deliver": (DeliverInput, "Pass one live request to the product's live version."),
}


async def run_tool(service: FrontDoorService, name: str, arguments: dict[str, Any] | None,
                   spent_s: float = 0) -> dict[str, Any]:
    """Raises ContractError for a call that cannot be answered. `spent_s` is the part of the deadline already used."""
    if name not in TOOLS:
        raise ContractError(f"unknown tool {name!r}")
    try:
        call = TOOLS[name][0].model_validate(arguments or {})
    except ValidationError as error:
        # Field names and reasons only: input values may hold tokens.
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise ContractError("invalid arguments: " + "; ".join(problems)) from None
    if name == "describe":
        output = service.describe()
    elif name == "submit_order":
        output = service.submit_order(call)
    elif name == "order_status":
        output = service.order_status(call)
    else:
        output = await (service.deliver(call, spent_s) if spent_s else service.deliver(call))
    return output.model_dump(exclude_none=True)  # an optional field without a value is left out
