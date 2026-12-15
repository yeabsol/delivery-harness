"""Can Aider write working code with a real model and nobody at the keyboard? Uses real quota.

    python scripts/probe_aider_live.py [provider:model-id ...]     (default: HARNESS_BUILDER_MODEL)

Aider receives one provider's key and nothing else. The checks below are never shown to it.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from harness.config import Settings
from harness.models import resolve
from harness.redact import redact_text
from harness.timeutil import utc_now_iso

TASK = """Write split_bill(total_cents, people) in split_bill.py.
It returns a list of whole cents, one per person, that adds up to total_cents exactly.
Shares differ by at most one cent, and the larger shares come first.
Raise ValueError if people is less than 1 or total_cents is negative. Use only the standard library."""
CHECKS = """
from split_bill import split_bill
assert split_bill(1000, 3) == [334, 333, 333]
assert split_bill(0, 2) == [0, 0] and split_bill(5, 1) == [5] and split_bill(2, 4) == [1, 1, 0, 0]
for bad in ((10, 0), (-1, 2)):
    try: split_bill(*bad)
    except ValueError: continue
    raise AssertionError(bad)
print("checks passed")
"""


def attempt(name: str) -> dict:
    provider, model = resolve(Settings.from_env(), name)
    with tempfile.TemporaryDirectory() as folder:
        work, home = Path(folder) / "work", Path(folder) / "home"
        work.mkdir(), home.mkdir()
        (work / "split_bill.py").write_text("")
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENAI_API_KEY": provider.api_key,
               "OPENAI_API_BASE": provider.base_url}
        report = {"live_model": True, "at": utc_now_iso(), "model": name, "task": TASK}
        started = time.monotonic()
        try:
            done = subprocess.run(
                ["aider", "--model", f"openai/{model}", "--edit-format", "whole", "--yes-always", "--no-git", "--no-stream",
                 "--no-auto-lint", "--no-check-update", "--no-show-model-warnings", "--no-show-release-notes",
                 "--analytics-disable", "--no-detect-urls", "--no-suggest-shell-commands", "--map-tokens", "0",
                 "--timeout", "150", "--message", TASK, "split_bill.py"],
                cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=400)
            report |= {"exit_code": done.returncode, "output_tail": redact_text((done.stdout + done.stderr)[-900:])}
        except subprocess.TimeoutExpired:
            report |= {"exit_code": None, "output_tail": "stopped after 400 s"}
        report["seconds"] = round(time.monotonic() - started, 1)
        report["code"] = (work / "split_bill.py").read_text()
        # The written code runs without any key in its environment.
        checked = subprocess.run([sys.executable, "-B", "-c", CHECKS], cwd=work, env={"PATH": os.environ["PATH"]},
                                 capture_output=True, text=True, timeout=30)
        report["checks"] = (checked.stdout + checked.stderr).strip()[-300:]
        return report | {"result": "PASS" if report["exit_code"] == 0 and checked.returncode == 0 else "FAIL"}


if __name__ == "__main__":
    names = sys.argv[1:] or [Settings.from_env().builder_model]
    reports = [attempt(name) for name in names]
    print(json.dumps(reports, indent=2))
    sys.exit(any(r["result"] != "PASS" for r in reports))
