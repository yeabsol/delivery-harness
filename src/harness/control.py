"""The operator's kill switch. It works on the harness's own records, so it also holds after a restart.

    python -m harness.control status
    python -m harness.control stop  RUN_ID|all  REASON
    python -m harness.control resume RUN_ID|all

In the container: docker exec CONTAINER python -m harness.control stop all "what happened"
A stop takes effect at the next model call and the next change to the client's systems. A change that was already sent is not taken back;
it keeps its key, so it is neither lost nor done twice after a resume. Live products still answer, and what they cannot finish waits.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .store import EVERYTHING, Store


def main(arguments: list[str], workdir: Path) -> int:
    command, run, reason = [*arguments, "", "", ""][0], [*arguments, "", ""][1], " ".join(arguments[2:]).strip()
    if command not in ("status", "stop", "resume") or command != "status" and not run or command == "stop" and not reason:
        print(__doc__, file=sys.stderr)
        return 2
    database = workdir / "state" / "harness.sqlite3"
    if not database.exists():  # never create an empty database: the switch would seem to work
        print(f"there is no harness database at {database}", file=sys.stderr)
        return 1
    store = Store(database)
    run_id = EVERYTHING if run == "all" else run
    known = {r["run_id"] for r in store.all("SELECT run_id FROM orders UNION SELECT run_id FROM releases")}
    if command != "status" and run_id != EVERYTHING and run_id not in known:
        print(f"there is no run {run!r}; known runs: {sorted(known) or 'none'}. Use all to stop everything", file=sys.stderr)
        return 1
    if command == "stop":
        store.stop_run(run_id, reason)
    elif command == "resume":
        store.resume_run(run_id)
    print(json.dumps({"stopped": store.all("SELECT * FROM stopped_runs ORDER BY at"), "known_runs": sorted(known),
                      "actions_sent_without_a_confirmed_result": store.all(
                          "SELECT product_id, idempotency_key, action, created_at FROM business_actions WHERE state='started' ORDER BY created_at")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], Path(os.environ.get("SIMHOURS_WORKDIR") or "/data")))
