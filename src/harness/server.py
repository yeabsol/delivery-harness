"""The harness process: the signed HTTPS door, the Relay connection and the background worker."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import mcp_types as types
import uvicorn
from mcp.server.lowlevel import Server
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import __version__
from .apps import AppHost
from .auth import SignatureMiddleware
from .builder import AiderBuilder
from .config import Settings
from .forge import DirectoryForge, GitHubForge
from .gateway import Gateway
from .models import require_distinct
from .pipeline import DIRECT, Pipeline
from .relay import Relay, RelayInbox
from .routing import Router
from .service import ContractError, FrontDoorService
from .store import CredentialStore, Store
from .tools import TOOLS, run_tool

log = logging.getLogger(__name__)


def build_mcp(service: FrontDoorService) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=name, description=text, input_schema=model.model_json_schema())
            for name, (model, text) in TOOLS.items()])

    async def call_tool(ctx, params) -> types.CallToolResult:
        try:
            return _result(await run_tool(service, params.name, params.arguments))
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
        self.gateway = self.host = None
        if settings.pipeline and settings.interim_direct:
            raise ValueError("Select the generated pipeline or the interim direct-answer mode")
        if settings.interim_direct:
            service_options = self._interim() | service_options
        elif settings.pipeline:
            service_options = self._pipeline() | service_options
        self.service = FrontDoorService(settings, self.store, self.credentials, **service_options)
        # Waits quietly until there is a key. Messages over the relay carry no signature: the key is the proof.
        self.inbox = RelayInbox(state / "relay_inbox.sqlite3")
        self.relay = Relay(settings.relay_url, settings.current_relay_key, self.service, self.inbox)
        # Stateless and JSON-only: no session is lost in a restart, and tunnels need no event streams.
        # Host checks are off because the public host name is the tunnel's; the signature protects the door.
        inner = build_mcp(self.service).streamable_http_app(
            streamable_http_path="/mcp", json_response=True, stateless_http=True, host="0.0.0.0",
            custom_starlette_routes=[Route("/healthz", _healthz, methods=["GET"])])
        self.app = SignatureMiddleware(inner, self.store, settings.current_registration_secret, settings.allowed_origins)
        self.server = uvicorn.Server(uvicorn.Config(
            self.app, host="0.0.0.0", port=settings.port, log_config=None, access_log=False, server_header=False,
            timeout_graceful_shutdown=10))

    def _pipeline(self) -> dict[str, Any]:
        """The build pipeline and the running apps, as the front door uses them."""
        settings, work = self.settings, self.settings.workdir
        require_distinct(settings)
        router = Router(settings, self.store, recordings=settings.recordings)
        self.gateway = Gateway(router)
        self.host = AppHost(self.store, self.credentials, router, self.gateway, work / "releases")

        def open_forge() -> GitHubForge | DirectoryForge:
            return (DirectoryForge(Path(settings.git_remote)) if settings.git_remote
                    else GitHubForge(settings.github_owner or "", settings.github_token or ""))

        builder = AiderBuilder(self.gateway)
        pipeline = Pipeline(work, self.store, self.credentials, router, self.gateway, self.host, open_forge, builder,
                            local_world=settings.local_world)
        return {"dispatcher": self.host, "processor": pipeline, "harnesses": [builder.name, DIRECT], "models": router.models()}

    def _interim(self) -> dict[str, Any]:
        from .interim import InterimHost, InterimPipeline, interim_router

        settings = self.settings
        router = interim_router(settings, self.store)
        gateway = Gateway(router)
        self.host = InterimHost(self.store, self.credentials, router, gateway, settings.workdir / "releases")
        processor = InterimPipeline(
            settings.workdir, self.store, self.credentials, router, gateway, self.host,
            lambda: DirectoryForge(Path(settings.git_remote)) if settings.git_remote else GitHubForge(
                settings.github_owner or "", settings.github_token or ""), None, local_world=settings.local_world)
        return {"dispatcher": self.host, "processor": processor, "harnesses": ["interim-direct"], "models": router.models()}

    async def serve(self) -> None:
        if self.gateway is None:
            return await self._serve()
        async with self.gateway.serving():
            await self._serve()

    async def _serve(self) -> None:
        worker = asyncio.create_task(self.service.run_worker())
        web = asyncio.create_task(self.server.serve())
        relay = asyncio.create_task(self.relay.run())
        try:
            # If the worker dies, stop: a front door that accepts work nobody does is worse than a restart.
            await asyncio.wait({worker, web}, return_when=asyncio.FIRST_COMPLETED)
            if worker.done():
                self.server.should_exit = True
                await web
                worker.result()
            web.result()
        finally:
            # The relay first: its unanswered messages stay on disk and get a proper answer after the restart.
            relay.cancel()
            await asyncio.gather(relay, return_exceptions=True)
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            if self.host:
                await self.host.close()
            await self.app.close()
            self.service.exporter.export_if_changed(now=True)
            self.store.close()
            self.credentials.close()
            self.inbox.close()
