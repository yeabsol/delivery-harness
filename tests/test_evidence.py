"""The export writes what the database holds, and nothing else."""

import json

from harness.evidence import QUERIES, export
from harness.store import Store


def test_nothing_happened_means_no_files(tmp_path):
    store = Store(tmp_path / "s.sqlite3")
    assert export(store, tmp_path / "out") == dict.fromkeys(QUERIES, 0) and not (tmp_path / "out").exists()


def test_records_match_the_database(tmp_path):
    store = Store(tmp_path / "s.sqlite3")
    product = store.create_order(order_id="o", run_id="r", kind="new_product", product_id=None, client_name="c",
                                 request_text="t", public={}, virtual_now="v", input_hash="h")[0]["product_id"]
    entry = store.start_stage(product_id=product, order_id="o", run_id="r", stage="plan", harness="h", model="m")
    store.finish_stage(entry, outcome="ok", duration_ms=5, input_tokens=3, output_tokens=4, cost_usd=0.0)
    store.claim_delivery(product_id=product, request_id="q", kind="k", virtual_now="v", request={}, retry_after_s=9)
    store.finish_delivery(product, "q", {"status": "handled", "served_by_version": "1"})
    assert export(store, tmp_path / "out") == dict.fromkeys(QUERIES, 0) | {"ledger": 1, "deliveries": 1}
    ledger = json.loads((tmp_path / "out/ledger/r" / f"{product}.jsonl").read_text())
    delivery = json.loads((tmp_path / "out/deliveries/r" / f"{product}.jsonl").read_text())
    assert (ledger["stage"], ledger["input_tokens"], ledger["outcome"]) == ("plan", 3, "ok")
    assert (delivery["request_id"], delivery["status"], delivery["served_by_version"]) == ("q", "handled", "1")
    assert delivery["received_at"] and delivery["answered_at"]
