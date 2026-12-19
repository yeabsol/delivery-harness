"""Persistent state in SQLite.

One process owns the database. Every change that must be atomic runs in one
IMMEDIATE transaction, so duplicates are decided by the database, not by timing.
Tokens live in a second file (CredentialStore), so this one can be shared as evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .redact import redact_text, register_secret
from .timeutil import utc_now_iso

SCHEMA_VERSION = 4
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products (
  product_id TEXT PRIMARY KEY, client_name TEXT NOT NULL, deliver_deadline_s REAL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  order_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('new_product','change')),
  product_id TEXT NOT NULL REFERENCES products(product_id), client_name TEXT NOT NULL, request_text TEXT NOT NULL,
  public_json TEXT NOT NULL, input_hash TEXT NOT NULL, virtual_now TEXT,
  state TEXT NOT NULL, stage TEXT NOT NULL, note TEXT NOT NULL, response_json TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS releases (
  product_id TEXT NOT NULL REFERENCES products(product_id), version TEXT NOT NULL,
  order_id TEXT NOT NULL REFERENCES orders(order_id), run_id TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('built','healthy','live','retired','failed')),
  repo_url TEXT NOT NULL, commit_sha TEXT NOT NULL, image_digest TEXT, notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, live_at TEXT, PRIMARY KEY (product_id, version));
CREATE UNIQUE INDEX IF NOT EXISTS one_live_release ON releases(product_id) WHERE state = 'live';
CREATE TABLE IF NOT EXISTS webhook_ids (
  webhook_id TEXT PRIMARY KEY, webhook_timestamp INTEGER NOT NULL, received_at TEXT NOT NULL,
  request_hash TEXT, result_json TEXT);
CREATE TABLE IF NOT EXISTS rejections (
  reason TEXT PRIMARY KEY, count INTEGER NOT NULL, last_webhook_id TEXT NOT NULL, last_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries (
  product_id TEXT NOT NULL, request_id TEXT NOT NULL, run_id TEXT, kind TEXT NOT NULL, virtual_now TEXT NOT NULL,
  request_json TEXT NOT NULL, input_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('processing','done','failed')),
  response_json TEXT, outcome_json TEXT, served_by_version TEXT,
  attempts INTEGER NOT NULL DEFAULT 0, received_at TEXT NOT NULL, answered_at TEXT, completed_at TEXT,
  PRIMARY KEY (product_id, request_id));
CREATE TABLE IF NOT EXISTS events (
  product_id TEXT NOT NULL, event_id TEXT NOT NULL, first_request_id TEXT NOT NULL,
  seen INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL, PRIMARY KEY (product_id, event_id));
CREATE TABLE IF NOT EXISTS business_actions (
  product_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, action TEXT NOT NULL, input_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('started','done')), result_json TEXT,
  created_at TEXT NOT NULL, completed_at TEXT, PRIMARY KEY (product_id, idempotency_key));
CREATE TABLE IF NOT EXISTS ledger (
  entry_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, order_id TEXT NOT NULL, run_id TEXT NOT NULL,
  stage TEXT NOT NULL, harness TEXT NOT NULL, model TEXT NOT NULL,
  input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL,
  started_at TEXT NOT NULL, finished_at TEXT, duration_ms INTEGER,
  outcome TEXT NOT NULL CHECK (outcome IN ('running','ok','failed','interrupted')),
  commit_sha TEXT, issue TEXT, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS pending_work (
  kind TEXT NOT NULL, ref TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('waiting','running','done','failed')),
  attempts INTEGER NOT NULL DEFAULT 0, not_before REAL NOT NULL, last_error TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (kind, ref));
-- Version 4: the build pipeline and the running apps.
CREATE TABLE IF NOT EXISTS conversations (
  order_id TEXT NOT NULL, seq INTEGER NOT NULL, run_id TEXT NOT NULL, product_id TEXT NOT NULL,
  person TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, why TEXT NOT NULL, asked_at TEXT NOT NULL,
  PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS questions_sent (
  order_id TEXT NOT NULL, person TEXT NOT NULL, question_key TEXT NOT NULL, question TEXT NOT NULL, why TEXT NOT NULL,
  sent_at TEXT NOT NULL, PRIMARY KEY (order_id, person, question_key));
CREATE TABLE IF NOT EXISTS model_calls (
  call_id INTEGER PRIMARY KEY, at REAL NOT NULL, run_id TEXT, product_id TEXT, entry_id TEXT, request_id TEXT,
  stage TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL,
  latency_ms INTEGER NOT NULL, outcome TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS model_calls_at ON model_calls(model, at);
CREATE TABLE IF NOT EXISTS service_calls (
  call_id INTEGER PRIMARY KEY, at TEXT NOT NULL, run_id TEXT, product_id TEXT NOT NULL, version TEXT NOT NULL,
  request_id TEXT, tool TEXT NOT NULL, idempotency_key TEXT, arguments_json TEXT NOT NULL, outcome TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '', latency_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
  product_id TEXT NOT NULL, approval_id TEXT NOT NULL, run_id TEXT, request_json TEXT NOT NULL,
  decision TEXT, decided_json TEXT, requested_at TEXT NOT NULL, decided_at TEXT, used_by TEXT,
  PRIMARY KEY (product_id, approval_id));
CREATE TABLE IF NOT EXISTS approval_records (
  product_id TEXT NOT NULL, approval_id TEXT NOT NULL, record_json TEXT NOT NULL, PRIMARY KEY (product_id, approval_id));
CREATE TABLE IF NOT EXISTS case_payments (
  product_id TEXT NOT NULL, key TEXT NOT NULL, tool TEXT NOT NULL, owner TEXT NOT NULL, amount REAL NOT NULL, PRIMARY KEY (product_id, key));
CREATE TABLE IF NOT EXISTS settlements (
  product_id TEXT NOT NULL, key TEXT NOT NULL, tool TEXT NOT NULL, payment_id TEXT NOT NULL, event_json TEXT,
  PRIMARY KEY (product_id, tool, payment_id));
CREATE TABLE IF NOT EXISTS app_state (
  product_id TEXT NOT NULL, key TEXT NOT NULL, value_json TEXT NOT NULL, written_by TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (product_id, key));
CREATE TABLE IF NOT EXISTS stopped_runs (run_id TEXT PRIMARY KEY, reason TEXT NOT NULL, at TEXT NOT NULL);
"""

EVERYTHING = "*"  # as a run id in stopped_runs: every run, also one that has not started

# Order states come from Factory contract v1.
ORDER_TRANSITIONS = {
    "queued": {"discovering", "failed"},
    "discovering": {"building", "failed"},
    "building": {"testing", "failed"},
    "testing": {"building", "deploying", "failed"},
    "deploying": {"live", "failed"},
    "live": set(),
    "failed": {"queued"},
}


class RunStopped(Exception):
    """The kill switch of this run is on, or its budget is used up. The work waits until somebody lets the run go on."""

    waits = True
    retry_after_s = 15


class StoreError(Exception):
    pass


class KeyReuseError(StoreError):
    """The same idempotency key was used for a different action."""


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def _make_private(path: Path) -> None:
    """Only the harness's own user may read the state, also when the files already exist.

    The folder comes first: once it is closed, nobody else can swap a file before it is opened.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "nt":  # no Unix modes; Windows is used for development only
        return
    side_files = [path.with_name(path.name + suffix) for suffix in ("", "-wal", "-shm", "-journal")]
    for item, expected, mode in [(path.parent, stat.S_ISDIR, 0o700), *((f, stat.S_ISREG, 0o600) for f in side_files)]:
        try:
            found = item.lstat()  # not stat: a link could point the tokens somewhere else
        except FileNotFoundError:
            continue
        if not expected(found.st_mode) or found.st_uid != os.geteuid():
            raise StoreError(f"{item} is not a private file or folder of this user")
        if stat.S_IMODE(found.st_mode) & 0o077:
            item.chmod(mode)


class _Database:
    def __init__(self, path: Path, schema: str):
        _make_private(path)
        # Owner-only from the first byte: SQLite gives its side files the mode of the main file.
        path.touch(mode=0o600)
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(schema)

    @contextmanager
    def tx(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def all(self, sql: str, *args) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args)]

    def one(self, sql: str, *args) -> dict[str, Any] | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._db.close()


class CredentialStore(_Database):
    """Run tokens, kept apart from everything that is exported or shown to a model."""

    def __init__(self, path: Path):
        super().__init__(path, """CREATE TABLE IF NOT EXISTS credentials (
            order_id TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (order_id, name));""")
        for row in self.all("SELECT value FROM credentials"):
            register_secret(row["value"])

    def save(self, order_id: str, credentials: dict[str, str]) -> None:
        """Replace whatever an earlier, unaccepted attempt left. Never called for an accepted order."""
        with self.tx() as db:
            db.execute("DELETE FROM credentials WHERE order_id=?", (order_id,))
            for name, value in credentials.items():
                register_secret(value)
                db.execute("INSERT INTO credentials VALUES (?,?,?)", (order_id, name, value))

    def delete(self, order_id: str) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM credentials WHERE order_id=?", (order_id,))

    def keep_only(self, order_ids: set[str]) -> None:
        """Forget tokens of orders that were never accepted, such as after a crash between the two databases."""
        for row in self.all("SELECT DISTINCT order_id FROM credentials"):
            if row["order_id"] not in order_ids:
                self.delete(row["order_id"])

    def get(self, order_id: str, name: str) -> str | None:
        row = self.one("SELECT value FROM credentials WHERE order_id=? AND name=?", order_id, name)
        return row["value"] if row else None


class Store(_Database):
    def __init__(self, path: Path):
        super().__init__(path, SCHEMA)
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        found = self.one("SELECT value FROM meta WHERE key='schema_version'")["value"]
        if found == "1":
            self._add_run_to_deliveries()
            found = "2"
        if found == "2":
            self._add_results_to_webhook_ids()
            found = "3"
        if found == "3":  # only new tables, which exist by now
            with self.tx() as db:
                db.execute("UPDATE meta SET value='4' WHERE key='schema_version'")
            found = "4"
        if found != str(SCHEMA_VERSION):
            raise StoreError(f"database schema {found} is not supported (expected {SCHEMA_VERSION})")

    # A delivery belongs to the run whose release was live when it arrived. Before the first release that is the
    # run of the product's first order. An order that is only queued changes nothing.
    _RUN = """COALESCE(
        (SELECT run_id FROM releases WHERE product_id=?1 AND live_at<=?2 ORDER BY live_at DESC, rowid DESC LIMIT 1),
        (SELECT run_id FROM orders WHERE product_id=?1 ORDER BY created_at, rowid LIMIT 1))"""

    def _add_run_to_deliveries(self) -> None:
        with self.tx() as db:
            db.execute("ALTER TABLE deliveries ADD COLUMN run_id TEXT")
            for row in db.execute("SELECT product_id, request_id, received_at FROM deliveries").fetchall():
                db.execute(f"UPDATE deliveries SET run_id={self._RUN} WHERE product_id=?1 AND request_id=?3",
                           (row["product_id"], row["received_at"], row["request_id"]))
            db.execute("UPDATE meta SET value='2' WHERE key='schema_version'")

    def _add_results_to_webhook_ids(self) -> None:
        with self.tx() as db:
            db.execute("ALTER TABLE webhook_ids ADD COLUMN request_hash TEXT")
            db.execute("ALTER TABLE webhook_ids ADD COLUMN result_json TEXT")
            db.execute("UPDATE meta SET value='3' WHERE key='schema_version'")

    @property
    def changes(self) -> int:
        """Grows whenever a row changes."""
        return self._db.total_changes

    # --- front door authentication -------------------------------------------------
    def claim_webhook_id(self, webhook_id: str, timestamp: int, request_hash: str) -> dict[str, Any]:
        """Tie an id to the first request that used it. Says whether this one differs, and the kept result if any.

        An id without a result was cut off by a restart or ended in an error. Running it again is safe, because
        orders and deliveries are stored once under their own ids.
        """
        with self.tx() as db:
            db.execute("""INSERT OR IGNORE INTO webhook_ids (webhook_id,webhook_timestamp,received_at,request_hash)
                          VALUES (?,?,?,?)""", (webhook_id, timestamp, utc_now_iso(), request_hash))
            # Rows from before version 3 have no hash yet.
            db.execute("UPDATE webhook_ids SET request_hash=? WHERE webhook_id=? AND request_hash IS NULL",
                       (request_hash, webhook_id))
            row = db.execute("SELECT * FROM webhook_ids WHERE webhook_id=?", (webhook_id,)).fetchone()
            return {"conflict": row["request_hash"] != request_hash,
                    "result": json.loads(row["result_json"]) if row["result_json"] else None}

    def keep_webhook_result(self, webhook_id: str, result: dict[str, Any]) -> None:
        with self.tx() as db:
            db.execute("UPDATE webhook_ids SET result_json=? WHERE webhook_id=? AND result_json IS NULL",
                       (canonical(result), webhook_id))

    def record_rejection(self, webhook_id: str, reason: str) -> None:
        """Counted by reason, so refused traffic cannot fill the disk."""
        with self.tx() as db:
            db.execute("""INSERT INTO rejections VALUES (?,1,?,?) ON CONFLICT(reason) DO UPDATE SET
                          count=count+1, last_webhook_id=excluded.last_webhook_id, last_at=excluded.last_at""",
                       (reason[:100], redact_text(webhook_id[:100]), utc_now_iso()))

    # --- orders ----------------------------------------------------------------------
    def create_order(self, *, order_id: str, run_id: str, kind: str, product_id: str | None, client_name: str,
                     request_text: str, public: dict[str, Any], virtual_now: str | None,
                     input_hash: str) -> tuple[dict[str, Any], bool]:
        """Store an order and its pending work together. Returns (order, newly created)."""
        now = utc_now_iso()
        with self.tx() as db:
            existing = db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if existing:
                return dict(existing), False
            if kind == "new_product":
                product_id = f"prd-{uuid.uuid4().hex[:12]}"
                db.execute("INSERT INTO products VALUES (?,?,NULL,?)", (product_id, client_name, now))
            elif not db.execute("SELECT 1 FROM products WHERE product_id=?", (product_id,)).fetchone():
                raise StoreError(f"unknown product_id {product_id!r}")
            response = {"accepted": True, "product_id": product_id,
                        "message": "Order accepted; work continues in the background."}
            db.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (order_id, run_id, kind, product_id, client_name, request_text, canonical(public), input_hash,
                        virtual_now, "queued", "queued", "", canonical(response), now, now))
            db.execute("INSERT INTO pending_work VALUES ('order',?,'waiting',0,?,NULL,?,?)",
                       (order_id, time.time(), now, now))
            return dict(db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()), True

    def order(self, order_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM orders WHERE order_id=?", order_id)

    def set_delivery_limit(self, product_id: str, seconds: float) -> None:
        with self.tx() as db:
            db.execute("UPDATE products SET deliver_deadline_s=? WHERE product_id=?", (seconds, product_id))

    def set_order_state(self, order_id: str, state: str, stage: str | None = None, note: str = "") -> None:
        with self.tx() as db:
            row = db.execute("SELECT state FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if not row:
                raise StoreError(f"unknown order {order_id!r}")
            if state != row["state"] and state not in ORDER_TRANSITIONS[row["state"]]:
                raise StoreError(f"order cannot go from {row['state']} to {state}")
            if state == "live" and not db.execute(
                    "SELECT 1 FROM releases WHERE order_id=? AND state='live'", (order_id,)).fetchone():
                raise StoreError("an order is live only when its own release is live")
            db.execute("UPDATE orders SET state=?, stage=?, note=?, updated_at=? WHERE order_id=?",
                       (state, stage or state, redact_text(note), utc_now_iso(), order_id))

    # --- releases ----------------------------------------------------------------------
    def add_release(self, *, product_id: str, version: str, order_id: str, run_id: str, repo_url: str,
                    commit_sha: str, image_digest: str | None = None, notes: str = "") -> None:
        with self.tx() as db:
            db.execute("""INSERT INTO releases (product_id,version,order_id,run_id,state,repo_url,commit_sha,
                          image_digest,notes,created_at) VALUES (?,?,?,?,'built',?,?,?,?,?)""",
                       (product_id, version, order_id, run_id, repo_url, commit_sha, image_digest, notes, utc_now_iso()))

    def mark_release_healthy(self, product_id: str, version: str) -> None:
        with self.tx() as db:
            if db.execute("UPDATE releases SET state='healthy' WHERE product_id=? AND version=? AND state='built'",
                          (product_id, version)).rowcount != 1:
                raise StoreError("only a built release can become healthy")

    def activate_release(self, product_id: str, version: str) -> None:
        """Switch the live version in one step. Only a healthy or previously live version qualifies."""
        with self.tx() as db:
            row = db.execute("SELECT state FROM releases WHERE product_id=? AND version=?",
                             (product_id, version)).fetchone()
            if not row or row["state"] not in ("healthy", "retired"):
                raise StoreError("only a healthy release can go live")
            db.execute("UPDATE releases SET state='retired' WHERE product_id=? AND state='live'", (product_id,))
            db.execute("UPDATE releases SET state='live', live_at=? WHERE product_id=? AND version=?",
                       (utc_now_iso(), product_id, version))

    def live_release(self, product_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM releases WHERE product_id=? AND state='live'", product_id)

    def release_for_order(self, order_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM releases WHERE order_id=? ORDER BY created_at DESC LIMIT 1", order_id)

    # --- deliveries ------------------------------------------------------------------------
    def claim_delivery(self, *, product_id: str, request_id: str, kind: str, virtual_now: str,
                       request: dict[str, Any], retry_after_s: float,
                       interim_deadline: float | None = None, settlement_key: str | None = None) -> tuple[dict[str, Any], bool]:
        """Record a delivery once. The work item lets a restarted harness finish it."""
        now = utc_now_iso()
        with self.tx() as db:
            if request_id.startswith("webhook:"):
                # Store notification and refund aliases atomically with the first delivery.
                wire_key = "_settlement-webhook/" + request_id
                wire = db.execute("SELECT value_json FROM app_state WHERE product_id=? AND key=?",
                                  (product_id, wire_key)).fetchone()
                if wire:
                    request_id = json.loads(wire["value_json"])
                elif settlement_key is not None:
                    event_key = "_settlement-event/" + settlement_key
                    event = db.execute("SELECT value_json FROM app_state WHERE product_id=? AND key=?",
                                       (product_id, event_key)).fetchone()
                    existing = db.execute("SELECT 1 FROM deliveries WHERE product_id=? AND request_id=?",
                                          (product_id, request_id)).fetchone()
                    if not existing:
                        if event:
                            request_id = json.loads(event["value_json"])
                        else:
                            # An existing volume may have processed this refund before aliases were introduced.
                            first = db.execute("""SELECT request_id FROM deliveries WHERE product_id=? AND kind='refund.settled'
                                                AND request_id LIKE 'webhook:%' AND json_extract(request_json,'$.payload.refund_id')=?
                                                ORDER BY received_at, rowid LIMIT 1""", (product_id, settlement_key)).fetchone()
                            if first:
                                request_id = first["request_id"]
                            self._put_state(db, product_id, event_key, request_id, "transport")
                    self._put_state(db, product_id, wire_key, request_id, "transport")
            created = db.execute(
                f"""INSERT OR IGNORE INTO deliveries (product_id,request_id,run_id,kind,virtual_now,request_json,input_hash,
                   state,received_at) VALUES (?1,?3,{self._RUN},?4,?5,?6,?7,'processing',?2)""",
                (product_id, now, request_id, kind, virtual_now, canonical(request), digest(request))).rowcount == 1
            if created:
                db.execute("INSERT INTO pending_work VALUES ('delivery',?,'waiting',0,?,NULL,?,?)",
                           (canonical([product_id, request_id]), time.time() + retry_after_s, now, now))
                if interim_deadline is not None:
                    self._put_state(db, product_id, "interim-deadline/" + request_id, interim_deadline, "transport")
            return dict(db.execute("SELECT * FROM deliveries WHERE product_id=? AND request_id=?",
                                   (product_id, request_id)).fetchone()), created

    def delivery(self, product_id: str, request_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM deliveries WHERE product_id=? AND request_id=?", product_id, request_id)

    def answer_delivery(self, product_id: str, request_id: str, response: dict[str, Any]) -> dict[str, Any]:
        """Store the first answer; later answers never replace it. Returns the stored one."""
        with self.tx() as db:
            return self._first_answer(db, product_id, request_id, response)

    @staticmethod
    def _first_answer(db, product_id: str, request_id: str, response: dict[str, Any]) -> dict[str, Any]:
        db.execute("""UPDATE deliveries SET response_json=?, served_by_version=?, answered_at=?
                      WHERE product_id=? AND request_id=? AND response_json IS NULL""",
                   (canonical(response), response.get("served_by_version"), utc_now_iso(), product_id, request_id))
        row = db.execute("SELECT response_json FROM deliveries WHERE product_id=? AND request_id=?",
                         (product_id, request_id)).fetchone()
        return json.loads(row["response_json"])

    def finish_delivery(self, product_id: str, request_id: str, outcome: dict[str, Any]) -> dict[str, Any]:
        """Record the final outcome, and use it as the answer if none was given yet."""
        with self.tx() as db:
            now = utc_now_iso()
            db.execute("""UPDATE deliveries SET outcome_json=?, state='done', completed_at=?
                          WHERE product_id=? AND request_id=? AND state='processing'""",
                       (canonical(outcome), now, product_id, request_id))
            db.execute("UPDATE pending_work SET state='done', updated_at=? WHERE kind='delivery' AND ref=?",
                       (now, canonical([product_id, request_id])))
            return self._first_answer(db, product_id, request_id, outcome)

    def start_delivery_attempt(self, product_id: str, request_id: str, version: str) -> int:
        """Count the attempt and note the version that is now handling an unanswered request."""
        with self.tx() as db:
            db.execute("""UPDATE deliveries SET served_by_version=?
                          WHERE product_id=? AND request_id=? AND response_json IS NULL""",
                       (version, product_id, request_id))
            return db.execute("""UPDATE deliveries SET attempts=attempts+1 WHERE product_id=? AND request_id=?
                                 RETURNING attempts""", (product_id, request_id)).fetchone()["attempts"]

    def fail_delivery(self, product_id: str, request_id: str, error: str, response: dict[str, Any]) -> None:
        """Stop working on a delivery and keep the reason. The answer is stored in the same step."""
        with self.tx() as db:
            self._first_answer(db, product_id, request_id, response)
            now = utc_now_iso()
            db.execute("""UPDATE deliveries SET state='failed', completed_at=?
                          WHERE product_id=? AND request_id=? AND state='processing'""", (now, product_id, request_id))
            db.execute("UPDATE pending_work SET state='failed', last_error=?, updated_at=? WHERE kind='delivery' AND ref=?",
                       (redact_text(error)[:500], now, canonical([product_id, request_id])))

    # --- business events and effects ----------------------------------------------------------
    def record_event(self, product_id: str, event_id: str, request_id: str) -> bool:
        """True the first time an event is seen, or when the same request is replayed after a crash."""
        now = utc_now_iso()
        with self.tx() as db:
            row = db.execute("""INSERT INTO events VALUES (?,?,?,1,?,?) ON CONFLICT(product_id,event_id)
                                DO UPDATE SET seen=seen+1, last_at=excluded.last_at RETURNING first_request_id""",
                             (product_id, event_id, request_id, now, now)).fetchone()
            return row["first_request_id"] == request_id

    def begin_action(self, product_id: str, key: str, action: str, params: dict[str, Any]) -> dict[str, Any]:
        """Claim a side effect. The caller acts when `new`, and repeats with the same key when `started`."""
        fingerprint = digest([action, params])
        with self.tx() as db:
            row = db.execute("SELECT * FROM business_actions WHERE product_id=? AND idempotency_key=?",
                             (product_id, key)).fetchone()
            if row is None:
                db.execute("INSERT INTO business_actions VALUES (?,?,?,?,'started',NULL,?,NULL)",
                           (product_id, key, action, fingerprint, utc_now_iso()))
                return {"status": "new", "result": None}
            if row["input_hash"] != fingerprint:
                raise KeyReuseError(f"idempotency key {key!r} was already used for a different action")
            return {"status": row["state"], "result": json.loads(row["result_json"]) if row["result_json"] else None}

    def finish_action(self, product_id: str, key: str, result: Any) -> None:
        with self.tx() as db:
            if db.execute("""UPDATE business_actions SET state='done', result_json=?, completed_at=?
                             WHERE product_id=? AND idempotency_key=? AND state='started'""",
                          (canonical(result), utc_now_iso(), product_id, key)).rowcount != 1:
                raise StoreError("no started action for this key")

    def note_answer(self, product_id: str, key: str, answer: Any) -> None:
        """What a service answered to an action that it has not completed yet. The action stays open."""
        with self.tx() as db:
            db.execute("UPDATE business_actions SET result_json=? WHERE product_id=? AND idempotency_key=? AND state='started'",
                       (canonical(answer), product_id, key))

    def open_actions(self, product_id: str) -> list[dict[str, Any]]:
        """Actions that a service accepted and has not completed yet, with the arguments that were sent."""
        return self.all("""SELECT idempotency_key, action, result_json, (SELECT arguments_json FROM service_calls s
                           WHERE s.product_id=a.product_id AND s.idempotency_key=a.idempotency_key ORDER BY call_id LIMIT 1) AS arguments_json
                           FROM business_actions a WHERE product_id=? AND state='started' AND result_json IS NOT NULL""", product_id)

    def sent_actions(self, product_id: str, request_id: str) -> list[dict[str, Any]]:
        """Actions that earlier attempts of this request began, finished or not."""
        return self.all("""SELECT DISTINCT a.idempotency_key, a.action, a.state FROM business_actions a JOIN service_calls s
                           ON s.product_id=a.product_id AND s.idempotency_key=a.idempotency_key
                           WHERE a.product_id=? AND s.request_id=?""", product_id, request_id)

    def forget_action(self, product_id: str, key: str) -> None:
        """Only for an action that is known never to have left the harness."""
        with self.tx() as db:
            db.execute("DELETE FROM business_actions WHERE product_id=? AND idempotency_key=? AND state='started'",
                       (product_id, key))
            db.execute("DELETE FROM case_payments WHERE product_id=? AND key=?", (product_id, key))

    def claim_settlement(self, product_id: str, key: str, tool: str, payment_ids: set[str], event: Any = None) -> bool:
        """One payment of the service proves one action. False if the evidence already belongs to another action."""
        with self.tx() as db:
            marks = ",".join("?" * len(payment_ids))
            if db.execute(f"SELECT 1 FROM settlements WHERE product_id=? AND tool=? AND payment_id IN ({marks}) AND key<>?",
                          (product_id, tool, *sorted(payment_ids), key)).fetchone():
                return False
            for found in payment_ids:
                db.execute("INSERT INTO settlements VALUES (?,?,?,?,?) ON CONFLICT DO UPDATE SET event_json=COALESCE(event_json, excluded.event_json)",
                           (product_id, key, tool, found, canonical(event) if event else None))
            return True

    def note_case_payment(self, product_id: str, key: str, tool: str, owner: str, amount: float) -> None:
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO case_payments VALUES (?,?,?,?,?)", (product_id, key, tool, owner, amount))

    def case_payments(self, product_id: str, tool: str, owner: str) -> list[dict[str, Any]]:
        return self.all("SELECT key, amount FROM case_payments WHERE product_id=? AND tool=? AND owner=?", product_id, tool, owner)

    # --- stage ledger ---------------------------------------------------------------------------
    def start_stage(self, *, product_id: str, order_id: str, run_id: str, stage: str, harness: str,
                    model: str, issue: str | None = None) -> str:
        entry_id = f"stg-{uuid.uuid4().hex[:12]}"
        with self.tx() as db:
            db.execute("""INSERT INTO ledger (entry_id,product_id,order_id,run_id,stage,harness,model,started_at,
                          outcome,issue) VALUES (?,?,?,?,?,?,?,?,'running',?)""",
                       (entry_id, product_id, order_id, run_id, stage, harness, model, utc_now_iso(), issue))
        return entry_id

    def finish_stage(self, entry_id: str, *, outcome: str, duration_ms: int, input_tokens: int | None = None,
                     output_tokens: int | None = None, cost_usd: float | None = None,
                     commit_sha: str | None = None, note: str = "", model: str | None = None) -> None:
        """`model` replaces the planned model when another one did the work."""
        with self.tx() as db:
            if db.execute("""UPDATE ledger SET outcome=?, duration_ms=?, input_tokens=?, output_tokens=?, cost_usd=?,
                             commit_sha=?, note=?, finished_at=?, model=COALESCE(?, model)
                             WHERE entry_id=? AND outcome='running'""",
                          (outcome, duration_ms, input_tokens, output_tokens, cost_usd, commit_sha,
                           redact_text(note), utc_now_iso(), model, entry_id)).rowcount != 1:
                raise StoreError("a ledger entry is finished once")

    def stage_usage(self, entry_id: str) -> dict[str, Any]:
        """What the calls of one stage add up to. The ledger's figures come from here and nowhere else."""
        return self.one("""SELECT SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
            CASE WHEN SUM(cost_usd IS NULL) > 0 THEN NULL ELSE COALESCE(SUM(cost_usd), 0) END AS cost_usd, COUNT(*) AS calls,
            (SELECT GROUP_CONCAT(model, ', ') FROM (SELECT DISTINCT model FROM model_calls
             WHERE entry_id=?1 AND outcome='ok' ORDER BY call_id)) AS models FROM model_calls WHERE entry_id=?1""", entry_id)

    # --- conversations, models and services --------------------------------------------------------------
    def add_answer(self, order: dict[str, Any], person: str, question: str, answer: str, why: str) -> int:
        with self.tx() as db:
            seq = db.execute("SELECT COUNT(*)+1 AS n FROM conversations WHERE order_id=?", (order["order_id"],)).fetchone()["n"]
            db.execute("INSERT INTO conversations VALUES (?,?,?,?,?,?,?,?,?)",
                       (order["order_id"], seq, order["run_id"], order["product_id"], person, redact_text(question),
                        redact_text(answer), redact_text(why), utc_now_iso()))
            return seq

    def conversation(self, order_id: str) -> list[dict[str, Any]]:
        return self.all("SELECT * FROM conversations WHERE order_id=? ORDER BY seq", order_id)

    @staticmethod
    def _question_key(question: str) -> str:
        """The same question in other capitals, spaces or punctuation is the same question."""
        return " ".join(re.findall(r"\w+", redact_text(question).casefold()))

    def _questions(self, db, order_id: str) -> set[tuple[str, str]]:
        """All that were sent or possibly sent, including conversations from before this table existed."""
        return {(r["person"], r["question_key"]) for r in
                db.execute("SELECT person, question_key FROM questions_sent WHERE order_id=?", (order_id,))} | {
                (r["person"], self._question_key(r["question"])) for r in
                db.execute("SELECT person, question FROM conversations WHERE order_id=?", (order_id,))}

    def reserve_question(self, order_id: str, person: str, question: str, why: str, limit: int) -> str:
        """Count a question before it is sent, so neither a crash nor a lost answer can hide it. Returns `new`, `known` or `full`."""
        key = self._question_key(question)
        with self.tx() as db:
            kept = self._questions(db, order_id)
            if (person, key) in kept:
                return "known"
            if len(kept) >= limit:
                return "full"
            db.execute("INSERT INTO questions_sent VALUES (?,?,?,?,?,?)",
                       (order_id, person, key, redact_text(question), redact_text(why), utc_now_iso()))
            return "new"

    def release_question(self, order_id: str, person: str, question: str) -> None:
        """Only for a question that is known never to have left the harness."""
        with self.tx() as db:
            db.execute("DELETE FROM questions_sent WHERE order_id=? AND person=? AND question_key=?",
                       (order_id, person, self._question_key(question)))

    def questions_used(self, order_id: str) -> int:
        with self.tx() as db:
            return len(self._questions(db, order_id))

    def unrecorded_questions(self, order_id: str) -> list[dict[str, Any]]:
        """Counted, but without an entry in the conversation: the harness stopped before it could write down what came back."""
        told = {(r["person"], self._question_key(r["question"])) for r in self.conversation(order_id)}
        return [r for r in self.all("SELECT * FROM questions_sent WHERE order_id=? ORDER BY sent_at, rowid", order_id)
                if (r["person"], r["question_key"]) not in told]

    def add_model_call(self, **values: Any) -> None:
        self._insert("model_calls", values)

    def reserve_model_call(self, values: dict[str, Any], *, day: float, per_day: int | None, per_minute: int, per_run: int,
                           paid_cap: float | None = None) -> int | None:
        """Counts a call before it is sent, in one step with the look at the limits, so calls at the same time cannot share the last place.
        A paid call brings the most that it can cost as `cost_usd`; with `paid_cap` it leaves only if all costs together stay within it.
        Returns its number, or None if there is no place or the run is stopped. A call that is cut off stays counted: it may have arrived."""
        with self.tx() as db:
            name, run = values["model"], values["run_id"]
            used = db.execute("""SELECT COALESCE(SUM(at>=?),0) AS day, COALESCE(SUM(at>=?),0) AS minute FROM model_calls
                                 WHERE model=? AND outcome!='recorded'""", (day, values["at"] - 60, name)).fetchone()
            made = db.execute("SELECT COUNT(*) AS n FROM model_calls WHERE run_id=?", (run,)).fetchone()["n"] if run else 0
            if per_day and used["day"] >= per_day or used["minute"] >= per_minute or run and made >= per_run or db.execute(
                    "SELECT 1 FROM stopped_runs WHERE run_id IN (?,?)", (run or EVERYTHING, EVERYTHING)).fetchone():
                return None
            if paid_cap is not None and db.execute("SELECT COALESCE(SUM(cost_usd),0) AS usd FROM model_calls").fetchone()["usd"] + values["cost_usd"] > paid_cap:
                return None
            values = values | {"latency_ms": 0, "outcome": "started"}
            return db.execute(f"INSERT INTO model_calls ({','.join(values)}) VALUES ({','.join('?' * len(values))})", list(values.values())).lastrowid

    def settle_model_call(self, call_id: int, **values: Any) -> None:
        with self.tx() as db:
            db.execute(f"UPDATE model_calls SET {','.join(f'{k}=?' for k in values)} WHERE call_id=?",
                       [*(redact_text(v) if isinstance(v, str) else v for v in values.values()), call_id])

    def drop_model_call(self, call_id: int) -> None:
        """Only for a call that is known never to have left the harness."""
        with self.tx() as db:
            db.execute("DELETE FROM model_calls WHERE call_id=? AND outcome='started'", (call_id,))

    def add_service_call(self, **values: Any) -> None:
        self._insert("service_calls", values)

    def _insert(self, table: str, values: dict[str, Any]) -> None:
        with self.tx() as db:
            db.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                       [redact_text(v) if isinstance(v, str) else v for v in values.values()])

    def stop_run(self, run_id: str, reason: str) -> None:
        """The kill switch: no model call and no change to the world for this run after this."""
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO stopped_runs VALUES (?,?,?)", (run_id, redact_text(reason), utc_now_iso()))

    def resume_run(self, run_id: str) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM stopped_runs WHERE run_id=?", (run_id,))

    def stopped(self, run_id: str | None) -> str | None:
        """Why nothing may happen for this run. A stop of EVERYTHING also holds for calls that belong to no run."""
        row = self.one("SELECT reason FROM stopped_runs WHERE run_id IN (?,?) ORDER BY run_id!=?", run_id or EVERYTHING, EVERYTHING, EVERYTHING)
        return row["reason"] if row else None

    # --- approvals and app state ------------------------------------------------------------------------------
    def add_approval(self, product_id: str, approval_id: str, run_id: str | None, request: dict[str, Any],
                     record: dict[str, Any] | None = None) -> None:
        """`record`: what the approval is for, written once when it is requested (consent.py)."""
        with self.tx() as db:
            if record is not None:
                db.execute("INSERT OR IGNORE INTO approval_records VALUES (?,?,?)", (product_id, approval_id, canonical(record)))
            db.execute("""INSERT OR IGNORE INTO approvals (product_id,approval_id,run_id,request_json,requested_at)
                          VALUES (?,?,?,?,?)""", (product_id, approval_id, run_id, canonical(request), utc_now_iso()))

    def decide_approval(self, product_id: str, approval_id: str, decision: str, data: dict[str, Any], *,
                        case_state: tuple[str, dict, str] | None = None) -> None:
        """The first decision stands."""
        with self.tx() as db:
            changed = db.execute("""UPDATE approvals SET decision=?, decided_json=?, decided_at=?
                          WHERE product_id=? AND approval_id=? AND decision IS NULL""",
                       (decision, canonical(data), utc_now_iso(), product_id, approval_id)).rowcount
            if case_state is not None:
                if not changed:
                    raise StoreError("approval has already been decided or does not exist")
                self._put_state(db, product_id, *case_state)

    def approval(self, product_id: str, approval_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM approvals WHERE product_id=? AND approval_id=?", product_id, approval_id)

    def approval_record(self, product_id: str, approval_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT record_json FROM approval_records WHERE product_id=? AND approval_id=?", product_id, approval_id)
        return json.loads(row["record_json"]) if row else None

    def use_approval(self, product_id: str, approval_id: str, key: str) -> bool:
        """One approval covers one action. The same action may come back for it after a crash."""
        with self.tx() as db:
            return db.execute("""UPDATE approvals SET used_by=? WHERE product_id=? AND approval_id=?
                                 AND (used_by IS NULL OR used_by=?)""", (key, product_id, approval_id, key)).rowcount == 1

    def product_run(self, run_id: str) -> str | None:
        row = self.one("SELECT product_id FROM orders WHERE run_id=? ORDER BY created_at, rowid LIMIT 1", run_id)
        return row["product_id"] if row else None

    def put_state(self, product_id: str, key: str, value: Any, version: str) -> None:
        with self.tx() as db:
            self._put_state(db, product_id, key, value, version)

    @staticmethod
    def _put_state(db, product_id, key, value, version):
        db.execute("""INSERT INTO app_state VALUES (?,?,?,?,?) ON CONFLICT(product_id,key) DO UPDATE SET
                   value_json=excluded.value_json, written_by=excluded.written_by, updated_at=excluded.updated_at""",
                   (product_id, key, canonical(value), version, utc_now_iso()))

    def put_states(self, product_id: str, values: dict[str, Any], version: str) -> None:
        with self.tx() as db:
            for key, value in values.items():
                self._put_state(db, product_id, key, value, version)

    def get_state(self, product_id: str, key: str) -> Any:
        row = self.one("SELECT value_json FROM app_state WHERE product_id=? AND key=?", product_id, key)
        return json.loads(row["value_json"]) if row else None

    def states(self, product_id: str, prefix: str) -> dict[str, Any]:
        rows = self.all("SELECT key, value_json FROM app_state WHERE product_id=? AND key>=? AND key<? ORDER BY key", product_id, prefix, prefix + "\uffff")
        return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def answers(self, product_id: str, request_id: str) -> list[dict[str, Any]]:
        """What the client's services answered while this request was handled. `own`: the call changed something, with arguments that the app chose."""
        found = [{"tool": v["tool"], "arguments": v["arguments"], "value": v["value"], "own": False}
                 for v in self.states(product_id, f"_look/{request_id}/").values() if "tool" in v]
        for row in self.all("""SELECT DISTINCT a.action, s.arguments_json, a.result_json FROM business_actions a JOIN service_calls s
                               ON s.product_id=a.product_id AND s.idempotency_key=a.idempotency_key
                               WHERE a.product_id=? AND s.request_id=? AND a.state='done' AND a.result_json IS NOT NULL""", product_id, request_id):
            found.append({"tool": row["action"], "arguments": json.loads(row["arguments_json"]), "value": json.loads(row["result_json"]).get("value"), "own": True})
        return found

    def readings_of(self, product_id: str, request_id: str) -> list[dict[str, Any]]:
        return list(self.states(product_id, f"_read/{request_id}/").values())

    # --- pending work ---------------------------------------------------------------------------------
    def recover(self) -> dict[str, int]:
        """After a restart: requeue unfinished work and close ledger entries that were cut off."""
        now = utc_now_iso()
        with self.tx() as db:
            work = db.execute("UPDATE pending_work SET state='waiting', not_before=0, updated_at=? "
                              "WHERE state IN ('running','waiting')", (now,)).rowcount
            stages = db.execute("UPDATE ledger SET outcome='interrupted', finished_at=? WHERE outcome='running'",
                                (now,)).rowcount
            return {"requeued_work": work, "interrupted_stages": stages}

    def next_work(self) -> dict[str, Any] | None:
        with self.tx() as db:
            row = db.execute("""UPDATE pending_work SET state='running', attempts=attempts+1, updated_at=?
                WHERE rowid = (SELECT rowid FROM pending_work WHERE state='waiting' AND not_before<=?
                               ORDER BY not_before LIMIT 1) RETURNING *""", (utc_now_iso(), time.time())).fetchone()
            return dict(row) if row else None

    def postpone_delivery(self, product_id: str, request_id: str, delay_s: float) -> None:
        """Try an open delivery again soon. Its first attempt runs beside the work item, which is then still waiting."""
        with self.tx() as db:
            db.execute("""UPDATE pending_work SET state='waiting', not_before=?, updated_at=?
                          WHERE kind='delivery' AND ref=? AND state IN ('waiting','running')""",
                       (time.time() + delay_s, utc_now_iso(), canonical([product_id, request_id])))

    def uncount_attempt(self, kind: str, *ref: str) -> None:
        """A try that only met a stopped run or an open payment is no failure, so it takes nothing from the tries that are left."""
        with self.tx() as db:
            if kind == "order":
                db.execute("UPDATE pending_work SET attempts=MAX(attempts-1,0) WHERE kind='order' AND ref=?", ref)
            else:
                db.execute("UPDATE deliveries SET attempts=MAX(attempts-1,0) WHERE product_id=? AND request_id=?", ref)

    def settle_work(self, kind: str, ref: str, state: str, *, delay_s: float = 0, error: str | None = None) -> None:
        """Finish, fail or postpone a claimed item. An item already closed elsewhere stays closed."""
        with self.tx() as db:
            db.execute("""UPDATE pending_work SET state=?, not_before=?, last_error=?, updated_at=?
                          WHERE kind=? AND ref=? AND state='running'""",
                       (state, time.time() + delay_s, redact_text(error)[:500] if error else None,
                        utc_now_iso(), kind, ref))
