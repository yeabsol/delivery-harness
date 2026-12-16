"""Write the records graders read, straight from the database. Nothing is typed in by hand.

    <target>/ledger/<run>/<product>.jsonl
    <target>/deliveries/<run>/<product>.jsonl
    and the same for conversations, model_calls and service_calls

The harness exports by itself while it runs (Exporter). To compare files with the database:

    python -m harness.evidence <work directory>
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from .redact import redact_text
from .store import Store

log = logging.getLogger(__name__)
QUERIES = {
    "ledger": "SELECT * FROM ledger ORDER BY started_at, rowid",
    # The first answer and the final outcome can come from different versions, so both are named.
    "deliveries": """SELECT run_id, product_id, request_id, kind, virtual_now, state,
        json_extract(response_json,'$.status') AS status,
        json_extract(response_json,'$.served_by_version') AS served_by_version,
        json_extract(outcome_json,'$.status') AS final_status,
        json_extract(outcome_json,'$.served_by_version') AS final_served_by_version,
        attempts, received_at, answered_at, completed_at FROM deliveries ORDER BY received_at, rowid""",
    "conversations": "SELECT * FROM conversations ORDER BY asked_at, rowid",
    # Every model call and every service call, so each figure in the ledger can be added up again.
    "model_calls": "SELECT * FROM model_calls ORDER BY call_id",
    "service_calls": "SELECT * FROM service_calls ORDER BY call_id",
}


def _file_name(identifier: str | None) -> str:
    """A safe name. Ids come from outside; two different ones must never share a file, even on Windows."""
    if identifier is None:
        return "_no-run"
    if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", identifier):
        return identifier
    return f"{re.sub(r'[^A-Za-z0-9_-]', '_', identifier)[:40]}.{hashlib.sha256(identifier.encode()).hexdigest()[:16]}"


def _expected(store: Store) -> dict[str, dict[Path, list[str]]]:
    files: dict[str, dict[Path, list[str]]] = {}
    for kind, query in QUERIES.items():
        files[kind] = defaultdict(list)
        for row in store.all(query):
            path = Path(kind, _file_name(row["run_id"]), _file_name(row["product_id"]) + ".jsonl")
            files[kind][path].append(redact_text(json.dumps(row, ensure_ascii=False)))
    return files


def export(store: Store, target: Path) -> dict[str, int]:
    """No empty files: a missing file means nothing happened. A file is replaced in one step."""
    counts = {}
    for kind, files in _expected(store).items():
        counts[kind] = sum(map(len, files.values()))
        for name, lines in files.items():
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".partial")
            partial.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
            os.replace(partial, path)
    return counts


def reconcile(store: Store, target: Path) -> dict:
    """Compare every exported line with the database, in both directions."""
    expected = {name: lines for files in _expected(store).values() for name, lines in files.items()}
    found = {path.relative_to(target): path.read_text(encoding="utf-8").splitlines()
             for kind in QUERIES for path in (target / kind).rglob("*.jsonl")}
    problems = [f"{name.as_posix()}: {why}" for name in sorted({*expected, *found}) for why in [
        "missing" if name not in found else "not in the database" if name not in expected else
        "differs from the database" if expected[name] != found[name] else ""] if why]
    return {"files": {name.as_posix(): len(lines) for name, lines in sorted(found.items())},
            "records_in_database": sum(map(len, expected.values())), "records_in_files": sum(map(len, found.values())),
            "problems": problems, "result": "FAIL" if problems else "PASS"}


class Exporter:
    """Keeps the files up to date: after changes, at most every few seconds, and when the harness stops."""

    def __init__(self, store: Store, target: Path, every_s: float = 2.0):
        self.store, self.target, self.every_s = store, target, every_s
        self._seen, self._at = -1, float("-inf")

    def export_if_changed(self, now: bool = False) -> None:
        changes = self.store.changes
        if changes == self._seen or not (now or time.monotonic() - self._at >= self.every_s):
            return
        self._at = time.monotonic()
        try:
            export(self.store, self.target)
            self._seen = changes
        except Exception:  # serving requests matters more; the next round tries again
            log.exception("evidence export failed")


if __name__ == "__main__":
    workdir = Path(sys.argv[1])
    report = reconcile(Store(workdir / "state" / "harness.sqlite3"), workdir / "evidence")
    print(json.dumps(report, indent=2))
    sys.exit(report["result"] != "PASS")
