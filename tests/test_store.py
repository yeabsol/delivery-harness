import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from harness.store import CredentialStore, KeyReuseError, Store, StoreError

BUILD_STATES = ("discovering", "building", "testing", "deploying")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s.sqlite3")
    yield s
    s.close()


def order(store, order_id="o1", kind="new_product", product_id=None):
    return store.create_order(order_id=order_id, run_id="r1", kind=kind, product_id=product_id, client_name="c",
                              request_text="t", public={}, virtual_now="2030-01-01T00:00:00Z", input_hash="h")[0]


def release(store, product_id, version, order_id):
    store.add_release(product_id=product_id, version=version, order_id=order_id, run_id="r1", repo_url="u",
                      commit_sha="s")


def test_several_connections_agree_on_one_order_and_one_webhook(tmp_path):
    stores = [Store(tmp_path / "s.sqlite3") for _ in range(4)]
    with ThreadPoolExecutor(8) as pool:
        ids = {r["product_id"] for r in pool.map(lambda i: order(stores[i % 4]), range(40))}
        claims = list(pool.map(lambda i: stores[i % 4].claim_webhook_id("w", 1, f"request-{i}"), range(40)))
    assert len(ids) == 1 and sum(not c["conflict"] for c in claims) == 1


def test_live_needs_a_release_of_its_own(store):
    product = order(store)["product_id"]
    for state in BUILD_STATES:
        store.set_order_state("o1", state)
    with pytest.raises(StoreError):
        store.set_order_state("o1", "live")
    release(store, product, "1", "o1")
    with pytest.raises(StoreError):
        store.activate_release(product, "1")
    store.mark_release_healthy(product, "1")
    store.activate_release(product, "1")
    store.set_order_state("o1", "live")
    order(store, "o2", "change", product)
    for state in BUILD_STATES:
        store.set_order_state("o2", state)
    with pytest.raises(StoreError):  # version 1 is live, but this order has not released anything
        store.set_order_state("o2", "live")


def test_order_states_cannot_be_skipped(store):
    order(store)
    with pytest.raises(StoreError):
        store.set_order_state("o1", "deploying")


def test_switching_keeps_exactly_one_live_release(store):
    product = order(store)["product_id"]
    for version in ("1", "2"):
        release(store, product, version, "o1")
        store.mark_release_healthy(product, version)
        store.activate_release(product, version)
    assert store.live_release(product)["version"] == "2"
    store.activate_release(product, "1")  # rolling back is allowed
    assert [r["version"] for r in store.all("SELECT version FROM releases WHERE state='live'")] == ["1"]


def test_business_action_happens_once_and_keys_cannot_be_reused(store):
    with ThreadPoolExecutor(8) as pool:
        states = [r["status"] for r in pool.map(lambda _: store.begin_action("p", "k", "act", {"n": 1}), range(20))]
    assert states.count("new") == 1
    store.finish_action("p", "k", {"id": "x"})
    assert store.begin_action("p", "k", "act", {"n": 1}) == {"status": "done", "result": {"id": "x"}}
    with pytest.raises(KeyReuseError):
        store.begin_action("p", "k", "act", {"n": 2})


def test_a_replayed_request_is_not_its_own_duplicate_event(store):
    assert [store.record_event("p", "e", r) for r in ("r1", "r1", "r2")] == [True, True, False]


def test_ledger_entries_finish_once_and_restarts_are_visible(store):
    common = dict(product_id="p", order_id="o", run_id="r", harness="h", model="m")
    one, two = store.start_stage(stage="plan", **common), store.start_stage(stage="implement", **common)
    store.finish_stage(one, outcome="ok", duration_ms=5, input_tokens=1, output_tokens=2, cost_usd=0.0)
    with pytest.raises(StoreError):
        store.finish_stage(one, outcome="ok", duration_ms=5)
    store.recover()
    assert store.one("SELECT outcome FROM ledger WHERE entry_id=?", two)["outcome"] == "interrupted"


@pytest.mark.skipif(os.name == "nt", reason="uses Unix file modes")
def test_state_files_are_readable_by_the_owner_only(tmp_path):
    folder = tmp_path / "state"
    stores = [Store(folder / "s.sqlite3"), CredentialStore(folder / "c.sqlite3")]
    stores[1].save("o", {"world.app_token": "synthetic-token"})
    files = [folder, *folder.iterdir()]
    assert len(files) == 7 and all(f.stat().st_mode & 0o077 == 0 for f in files)
