"""Export one run's records from a harness database to JSON: orders, questions, ledger, model calls, deliveries, releases.

Usage: python scripts/export_records.py <database> <run id> <output file>. Tokens are kept in another file and never reach this one."""

import json
import sqlite3
import sys
from pathlib import Path

ORDERS = "order_id, run_id, kind, product_id, client_name, virtual_now, state, stage, note, created_at, updated_at"


def export(database: str, run: str) -> dict:
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row

    def rows(query: str) -> list[dict]:
        return [dict(r) for r in db.execute(query, (run,))]
    products = "(SELECT product_id FROM orders WHERE run_id=?)"
    return {"run_id": run, "orders": rows(f"SELECT {ORDERS} FROM orders WHERE run_id=? ORDER BY created_at"),
            "conversations": rows("SELECT * FROM conversations WHERE run_id=? ORDER BY order_id, seq"),
            "ledger": rows("SELECT * FROM ledger WHERE run_id=? ORDER BY started_at"),
            "model_calls": rows("SELECT * FROM model_calls WHERE run_id=? ORDER BY at"),
            "deliveries": rows("SELECT * FROM deliveries WHERE run_id=?"),
            "releases": rows(f"SELECT product_id, version, order_id, state, commit_sha, created_at, live_at FROM releases WHERE product_id IN {products}")}


if __name__ == "__main__":
    database, run, output = sys.argv[1:]
    Path(output).write_text(json.dumps(export(database, run), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
