import asyncio
import base64
import secrets
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from simhours_fake import FakeSimHours, new_delivery, new_order, rehearse, signed_headers  # noqa: E402,F401

from harness.config import Settings  # noqa: E402
from harness.contracts import DeliverOutput  # noqa: E402
from harness.server import Harness  # noqa: E402


def make_secret() -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def wait_http(url: str, seconds: float = 15) -> None:
    async with httpx2.AsyncClient() as http:
        for _ in range(int(seconds * 20)):
            try:
                if (await http.get(url)).status_code == 200:
                    return
            except httpx2.TransportError:
                pass
            await asyncio.sleep(0.05)
    raise TimeoutError(url)


class Running:
    def __init__(self, harness, secret):
        self.harness, self.secret = harness, secret
        self.url = f"http://127.0.0.1:{harness.settings.port}/mcp"
        self.sim = FakeSimHours(self.url, secret)

    async def raw(self, body: bytes, headers: dict[str, str], method: str = "POST", path: str = "/mcp"):
        base = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
        async with httpx2.AsyncClient() as http:
            return await http.request(method, self.url.removesuffix("/mcp") + path, content=body, headers=base | headers)


@asynccontextmanager
async def running(workdir, secret=None, *, deadline=60.0, allowed_origins=frozenset(), settings=None, prepare=None, **options):
    secret = secret or make_secret()
    extra = (settings or {}) | ({"allowed_origins": allowed_origins} if allowed_origins else {})
    harness = Harness(Settings(port=free_port(), workdir=Path(workdir), registration_secret=secret,
                               deliver_deadline_s=deadline, **extra), **options)
    if prepare:
        prepare(harness)
    task = asyncio.create_task(harness.serve())
    try:
        await wait_http(f"http://127.0.0.1:{harness.settings.port}/healthz")
        yield Running(harness, secret)
    finally:
        harness.server.should_exit = True
        await task


class RecordingApp:
    """Stands in for a product's app. Counts how often it really ran."""

    def __init__(self, delay: float = 0, failures: int = 0):
        self.delay, self.failures, self.seen = delay, failures, []

    async def dispatch(self, delivery):
        self.seen.append(delivery)
        await asyncio.sleep(self.delay)
        if self.failures:
            self.failures -= 1
            raise RuntimeError("synthetic failure")
        return DeliverOutput(request_id="the app must not choose this", status="handled", served_by_version="nor this",
                             summary=f"run {len(self.seen)}")


def make_live(store, order_id: str, version: str = "1") -> None:
    """Put a synthetic release in the database, as M2's deploy stage will do."""
    order = store.order(order_id)
    store.add_release(product_id=order["product_id"], version=version, order_id=order_id, run_id=order["run_id"],
                      repo_url="https://example.invalid/synthetic", commit_sha="0" * 40)
    store.mark_release_healthy(order["product_id"], version)
    store.activate_release(order["product_id"], version)
