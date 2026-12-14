"""Write the records graders read, straight from the database. Nothing is typed in by hand."""

from __future__ import annotations

import json
from pathlib import Path

from .redact import redact_text
from .store import Store


def _write(path: Path, rows: list[dict]) -> int:
    if rows:  # no empty files: a missing file means nothing happened
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(redact_text(json.dumps(r, ensure_ascii=False)) + "\n" for r in rows), encoding="utf-8")
    return len(rows)


def export(store: Store, target: Path) -> dict[str, int]:
    counts = {"ledger": 0, "deliveries": 0}
    for product in store.all("SELECT product_id FROM products ORDER BY created_at"):
        name = product["product_id"]
        counts["ledger"] += _write(target / "ledger" / f"{name}.jsonl", store.all(
            "SELECT * FROM ledger WHERE product_id=? ORDER BY started_at", name))
        counts["deliveries"] += _write(target / "deliveries" / f"{name}.jsonl", store.all(
            """SELECT request_id, kind, virtual_now, served_by_version, json_extract(response_json,'$.status') AS status,
               json_extract(outcome_json,'$.status') AS final_status, attempts, received_at, answered_at, completed_at
               FROM deliveries WHERE product_id=? ORDER BY received_at""", name))
    return counts
