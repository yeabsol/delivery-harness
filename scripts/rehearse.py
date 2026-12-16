"""One whole rehearsal in one container: the real harness and real free models against the synthetic world.

    python scripts/rehearse.py [minutes]      state and evidence stay in SIMHOURS_WORKDIR

Products go to plain Git remotes in the same folder unless HARNESS_REHEARSE_ON_GITHUB=1. No Sim Hours run is involved.
"""

import asyncio
import base64
import dataclasses
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rehearsal_world import play  # noqa: E402

from harness.config import Settings  # noqa: E402
from harness.evidence import reconcile  # noqa: E402
from harness.redact import configure_logging  # noqa: E402
from harness.server import Harness  # noqa: E402


async def main(minutes: float) -> int:
    secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
    settings = Settings.from_env()
    remote = None if os.environ.get("HARNESS_REHEARSE_ON_GITHUB") == "1" else str(settings.workdir / "remotes")
    settings = dataclasses.replace(settings, registration_secret=secret, relay_key=None, relay_key_file=None, pipeline=True,
                                   local_world=True, git_remote=remote)
    configure_logging(settings.log_level)
    harness = Harness(settings)
    serving = asyncio.create_task(harness.serve())
    try:
        while not harness.server.started:
            if serving.done():
                serving.result()
            await asyncio.sleep(0.05)
        report = await play(f"http://127.0.0.1:{settings.port}/mcp", secret, minutes, webhook=harness.relay._accept_webhook)
    finally:
        harness.server.should_exit = True
        await asyncio.gather(serving, return_exceptions=True)
    from harness.store import Store
    report["records"] = reconcile(Store(settings.workdir / "state" / "harness.sqlite3"), settings.workdir / "evidence")
    (settings.workdir / "rehearsal.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return report["result"] != "PASS"


if __name__ == "__main__":
    sys.exit(asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 90)))
