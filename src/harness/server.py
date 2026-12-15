"""MCP over Streamable HTTP, wrapped in signature checks."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import mcp_types as types
import uvicorn
from mcp.server.lowlevel import Server
from pydantic import BaseModel, ValidationError
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import __version__
from .auth import SignatureMiddleware
from .config import Settings
from .contracts import DeliverInput, DescribeInput, OrderStatusInput, SubmitOrderInput
from .service import ContractError, FrontDoorService
from .store import CredentialStore, Store

log = logging.getLogger(__name__)

TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    "describe": (DescribeInput, "What this harness is and which contract version it speaks."),
    "submit_order": (SubmitOrderInput, "Accept an order for a new product or a change; work runs in the background."),
    "order_status": (OrderStatusInput, "Where an order stands."),
    "deliver": (DeliverInput, "Pass one live request to the product's live version."),
}


def build_mcp(service: FrontDoorService) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=name, description=text, input_schema=model.model_json_schema())
            for name, (model, text) in TOOLS.items()])

    async def call_tool(ctx, params) -> types.CallToolResult:
        try:
            if params.name not in TOOLS:
                raise ContractError(f"unknown tool {params.name!r}")
            arguments = TOOLS[params.name][0].model_validate(params.arguments or {})
            if params.name == "describe":
                output = service.describe()
            elif params.name == "submit_order":
                output = service.submit_order(arguments)
            elif params.name == "order_status":
                output = service.order_status(arguments)
            else:
                output = await service.deliver(arguments)
            return _result(output.model_dump(exclude_none=True))  # an optional field without a value is left out
        except ValidationError as error:
            # Field names and reasons only: input values may hold tokens.
            problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
            return _error("invalid arguments: " + "; ".join(problems))
        except ContractError as error:
            return _error(str(error))

    return Server(service.settings.name, version=__version__, on_list_tools=list_tools, on_call_tool=call_tool)


def _result(data: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(data))],
                                structured_content=data)


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], is_error=True)


async def _healthz(request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


class Harness:
    """Everything one harness process owns."""

    def __init__(self, settings: Settings, **service_options: Any):
        self.settings = settings
        state = settings.workdir / "state"
        self.store = Store(state / "harness.sqlite3")
        self.credentials = CredentialStore(state / "credentials.sqlite3")
        self.service = FrontDoorService(settings, self.store, self.credentials, **service_options)
        # Stateless and JSON-only: no session is lost in a restart, and tunnels need no event streams.
        # Host checks are off because the public host name is the tunnel's; the signature protects the door.
        inner = build_mcp(self.service).streamable_http_app(
            streamable_http_path="/mcp", json_response=True, stateless_http=True, host="0.0.0.0",
            custom_starlette_routes=[Route("/healthz", _healthz, methods=["GET"])])
        self.app = SignatureMiddleware(inner, self.store, settings.current_registration_secret, settings.allowed_origins)
        self.server = uvicorn.Server(uvicorn.Config(
            self.app, host="0.0.0.0", port=settings.port, log_config=None, access_log=False, server_header=False,
            timeout_graceful_shutdown=10))

    async def serve(self) -> None:
        worker = asyncio.create_task(self.service.run_worker())
        web = asyncio.create_task(self.server.serve())
        try:
            # If the worker dies, stop: a front door that accepts work nobody does is worse than a restart.
            await asyncio.wait({worker, web}, return_when=asyncio.FIRST_COMPLETED)
            if worker.done():
                self.server.should_exit = True
                await web
                worker.result()
            web.result()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await self.app.close()
            self.service.exporter.export_if_changed(now=True)
            self.store.close()
            self.credentials.close()
