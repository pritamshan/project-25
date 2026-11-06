## `webhook_receiver.py`

```python
"""Payment provider webhook receiver (FastAPI + SQLite).

Run with:
    WEBHOOK_SECRET=... WEBHOOK_DB=webhooks.db uvicorn webhook_receiver:build_app --factory
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import sqlite3
import time
from datetime import datetime
from typing import Callable, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

TOLERANCE_SECONDS = 300
DB_BUSY_TIMEOUT_SECONDS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_events (
    event_id    TEXT PRIMARY KEY,
    event_type  TEXT NOT NULL,
    received_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id     TEXT PRIMARY KEY,
    status         TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    amount_pence   INTEGER NOT NULL,
    refunded_pence INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS refunds (
    event_id     TEXT PRIMARY KEY,
    payment_id   TEXT NOT NULL,
    amount_pence INTEGER NOT NULL,
    applied      INTEGER NOT NULL DEFAULT 0 CHECK (applied IN (0, 1))
);
CREATE INDEX IF NOT EXISTS refunds_pending ON refunds (payment_id) WHERE applied = 0;
"""


class Event(BaseModel):
    id: str = Field(min_length=1)
    type: Literal["payment.succeeded", "payment.failed", "refund.created"]
    payment_id: str = Field(min_length=1)
    amount_pence: int = Field(ge=0)
    created_at: datetime


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=DB_BUSY_TIMEOUT_SECONDS, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path: str) -> None:
    conn = _connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
    finally:
        conn.close()


def _settle_refunds(conn: sqlite3.Connection, payment_id: str) -> None:
    """Apply every pending refund for a payment, once, if the payment has succeeded."""
    payment = conn.execute(
        "SELECT status FROM payments WHERE payment_id = ?", (payment_id,)
    ).fetchone()
    if payment is None or payment["status"] != "succeeded":
        return  # refunds stay pending until a successful payment is recorded
    pending = conn.execute(
        "SELECT event_id, amount_pence FROM refunds "
        "WHERE payment_id = ? AND applied = 0 ORDER BY event_id",
        (payment_id,),
    ).fetchall()
    for refund in pending:
        conn.execute("UPDATE refunds SET applied = 1 WHERE event_id = ?", (refund["event_id"],))
        conn.execute(
            "UPDATE payments SET refunded_pence = refunded_pence + ? WHERE payment_id = ?",
            (refund["amount_pence"], payment_id),
        )


def _apply(conn: sqlite3.Connection, event: Event) -> None:
    if event.type == "payment.succeeded":
        conn.execute(
            """
            INSERT INTO payments (payment_id, status, amount_pence) VALUES (?, 'succeeded', ?)
            ON CONFLICT (payment_id) DO UPDATE
                SET status = 'succeeded', amount_pence = excluded.amount_pence
                WHERE payments.status <> 'succeeded'
            """,
            (event.payment_id, event.amount_pence),
        )
    elif event.type == "payment.failed":
        # DO NOTHING: a failure never downgrades a payment that already succeeded.
        conn.execute(
            """
            INSERT INTO payments (payment_id, status, amount_pence) VALUES (?, 'failed', ?)
            ON CONFLICT (payment_id) DO NOTHING
            """,
            (event.payment_id, event.amount_pence),
        )
    else:  # refund.created: store it, then apply it if its payment is already known
        conn.execute(
            "INSERT INTO refunds (event_id, payment_id, amount_pence) VALUES (?, ?, ?)",
            (event.id, event.payment_id, event.amount_pence),
        )
    _settle_refunds(conn, event.payment_id)


def record_event(db_path: str, event: Event, received_at: int) -> bool:
    """Apply an event exactly once. Returns False if it was already processed."""
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")  # takes the write lock now; concurrent copies queue here
        try:
            inserted = conn.execute(
                """
                INSERT INTO processed_events (event_id, event_type, received_at)
                VALUES (?, ?, ?) ON CONFLICT (event_id) DO NOTHING
                """,
                (event.id, event.type, received_at),
            ).rowcount
            if inserted == 0:
                conn.execute("COMMIT")
                return False
            _apply(conn, event)
            conn.execute("COMMIT")
            return True
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _sign(secret: bytes, timestamp: str, body: bytes) -> str:
    return hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _problem(status: int, code: str, retry_after: int | None = None) -> JSONResponse:
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse({"error": code}, status_code=status, headers=headers)


def create_app(
    secret: bytes,
    db_path: str,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    init_db(db_path)
    app = FastAPI(title="payment-webhooks")

    @app.post("/webhooks/payments")
    async def receive(request: Request) -> JSONResponse:
        body = await request.body()  # raw bytes: the signature covers exactly what was sent

        signature = request.headers.get("X-Signature")
        timestamp = request.headers.get("X-Timestamp")
        if not signature or not timestamp:
            return _problem(400, "missing_headers")
        try:
            sent_at = int(timestamp)
        except ValueError:
            return _problem(400, "bad_timestamp")

        # Authenticate before anything else, so unauthenticated callers learn nothing.
        expected = _sign(secret, timestamp, body)
        if not hmac.compare_digest(expected.encode(), signature.strip().encode()):
            return _problem(401, "bad_signature")

        if abs(clock() - sent_at) > TOLERANCE_SECONDS:
            return _problem(401, "stale_timestamp")

        try:
            event = Event.model_validate_json(body)
        except ValueError:  # pydantic's ValidationError is a ValueError (covers bad JSON too)
            return _problem(400, "invalid_payload")

        try:
            processed = await asyncio.to_thread(record_event, db_path, event, int(clock()))
        except sqlite3.OperationalError:  # locked for too long, or disk trouble
            return _problem(503, "database_unavailable", retry_after=5)

        return JSONResponse(
            {"status": "processed" if processed else "duplicate", "event_id": event.id}
        )

    return app


def build_app() -> FastAPI:
    """Factory for uvicorn --factory; reads configuration from the environment."""
    return create_app(
        secret=os.environ["WEBHOOK_SECRET"].encode(),
        db_path=os.environ.get("WEBHOOK_DB", "webhooks.db"),
    )
```

## `test_webhook_receiver.py`

```python
import asyncio
import hashlib
import hmac
import json
import sqlite3

import httpx
import pytest

from webhook_receiver import create_app

SECRET = b"test-secret"
NOW = 1_800_000_000
PATH = "/webhooks/payments"


def sign(timestamp: str, body: bytes) -> str:
    return hmac.new(SECRET, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def make_body(**fields) -> bytes:
    event = {
        "id": "evt_1",
        "type": "payment.succeeded",
        "payment_id": "pay_1",
        "amount_pence": 1000,
        "created_at": "2026-12-04T10:00:00Z",
    }
    event.update(fields)
    return json.dumps(event).encode()


def signed(body: bytes, ts: int = NOW) -> dict:
    ts_str = str(ts)
    return {"X-Timestamp": ts_str, "X-Signature": sign(ts_str, body), "Content-Type": "application/json"}


def send(app, pairs):
    """Send several (body, headers) pairs concurrently through the ASGI app."""
    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await asyncio.gather(
                *(client.post(PATH, content=body, headers=headers) for body, headers in pairs)
            )
    return asyncio.run(go())


def post(app, body: bytes, headers: dict | None = None):
    return send(app, [(body, headers or signed(body))])[0]


def query(db_path: str, sql: str, args: tuple = ()):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "webhooks.db")


@pytest.fixture
def app(db_path):
    return create_app(SECRET, db_path, clock=lambda: NOW)


def test_duplicate_delivery_is_applied_once(app, db_path):
    payment = make_body(id="evt_pay", type="payment.succeeded")
    refund = make_body(id="evt_ref", type="refund.created", amount_pence=300)

    first = post(app, payment)
    again = post(app, payment)
    assert first.status_code == 200 and first.json()["status"] == "processed"
    assert again.status_code == 200 and again.json()["status"] == "duplicate"

    assert post(app, refund).json()["status"] == "processed"
    assert post(app, refund).json()["status"] == "duplicate"

    assert query(db_path, "SELECT COUNT(*) FROM processed_events") == [(2,)]
    assert query(db_path, "SELECT refunded_pence FROM payments WHERE payment_id = 'pay_1'") == [(300,)]


def test_concurrent_identical_deliveries_are_applied_once(app, db_path):
    post(app, make_body(id="evt_pay", type="payment.succeeded"))

    refund = make_body(id="evt_ref", type="refund.created", amount_pence=250)
    responses = send(app, [(refund, signed(refund))] * 2)

    assert all(r.status_code == 200 for r in responses)
    assert sorted(r.json()["status"] for r in responses) == ["duplicate", "processed"]
    assert query(db_path, "SELECT refunded_pence FROM payments") == [(250,)]
    assert query(db_path, "SELECT COUNT(*) FROM refunds") == [(1,)]


def test_refund_before_payment_is_kept_and_applied_once(app, db_path):
    refund = make_body(id="evt_ref", type="refund.created", amount_pence=400)

    early = post(app, refund)
    assert early.status_code == 200
    assert query(db_path, "SELECT COUNT(*) FROM payments") == [(0,)]
    assert query(db_path, "SELECT applied FROM refunds") == [(0,)]

    post(app, make_body(id="evt_pay", type="payment.succeeded"))
    assert query(db_path, "SELECT refunded_pence FROM payments WHERE payment_id = 'pay_1'") == [(400,)]
    assert query(db_path, "SELECT applied FROM refunds") == [(1,)]

    # The provider retries the refund after the payment has arrived: must not apply again.
    assert post(app, refund).json()["status"] == "duplicate"
    assert query(db_path, "SELECT refunded_pence FROM payments") == [(400,)]


def test_bad_signature_is_rejected_and_nothing_is_stored(app, db_path):
    body = make_body()

    forged = post(app, body, {"X-Timestamp": str(NOW), "X-Signature": "0" * 64})
    assert forged.status_code == 401
    assert forged.json() == {"error": "bad_signature"}

    # Valid signature for one body must not validate a tampered body.
    tampered = make_body(amount_pence=1)
    mismatched = post(app, tampered, signed(body))
    assert mismatched.status_code == 401

    assert query(db_path, "SELECT COUNT(*) FROM processed_events") == [(0,)]


def test_stale_timestamp_is_rejected_and_nothing_is_stored(app, db_path):
    body = make_body()

    response = post(app, body, signed(body, ts=NOW - 301))

    assert response.status_code == 401
    assert response.json() == {"error": "stale_timestamp"}
    assert query(db_path, "SELECT COUNT(*) FROM processed_events") == [(0,)]
```

## Design decisions

- **Signature.** The HMAC-SHA256 covers `timestamp + "." + raw body bytes`, so the body is never re-serialised before checking. Comparison uses `hmac.compare_digest`. The signature is checked before the timestamp so unauthenticated callers get no information about the clock.
- **Replay window.** A 5-minute window (in either direction) limits replay. This only works if the provider signs each delivery attempt with a fresh `X-Timestamp`. If it reuses the original timestamp, any retry sent more than 5 minutes later is rejected forever and the event is lost. This needs confirming with the provider.
- **Exactly-once.** The event id is the primary key of `processed_events`. The insert and the business effect run in one `BEGIN IMMEDIATE` transaction, so either both commit or neither does. The immediate lock makes a concurrent copy wait, then see the row and return `duplicate`. Because the guarantee rests on SQLite's single writer, all instances must share one database file on one host. Several hosts would need Postgres or a similar database.
- **Out-of-order refunds.** A refund is always stored in `refunds` with `applied = 0`. Whenever a successful payment is recorded, pending refunds for it are applied in the same transaction and flagged `applied = 1`. A refund is never dropped and never applied twice. Refunds that wait for a payment that never arrives need an alert on their age.
- **Payment state.** `payment.failed` never overwrites a succeeded payment. `payment.succeeded` can replace a failed one.
- **Status codes.**

  | Case | Status | Provider retries? |
  |---|---|---|
  | Processed, or already processed | 200 | No |
  | Missing headers, non-numeric timestamp, invalid JSON or schema, unknown type | 400 | No, a retry cannot fix it |
  | Bad signature, stale timestamp | 401 | No |
  | Database locked for more than 5 s, or unavailable | 503 with `Retry-After` | Yes |
  | Unexpected exception | 500 | Yes |

- **Known gaps.** Refunds are not capped against the payment amount, and this should be added. Field names (`id`, `type`, `payment_id`, `amount_pence`, `created_at`) are assumed because the brief did not give them.
