"""Replay an interruption after interview completion and before service sampling."""
import asyncio
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.discovery import Findings, never_seen
from harness.pipeline import Folder, Pipeline
from test_service_examples import tool

with TemporaryDirectory() as directory:
    folder = Folder(Path(directory), "order")
    state = Findings(tools={"loans_find": tool(read_only=True)}, finished=True)
    folder.write("findings", asdict(state))
    recovered = asyncio.run(Pipeline._discover(None, {"order_id": "order", "product_id": "p"}, folder, None))
    print("Reopened after interview, before sample/reset:", recovered.finished, never_seen(recovered.tools, recovered.samples))
