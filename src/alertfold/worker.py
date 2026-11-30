"""Outbox dispatcher. Delivery is at least once; receivers must deduplicate by ID."""

import asyncio
import contextlib
import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from .db import Database, utcnow

LEASE = timedelta(seconds=30)
MAX_ATTEMPTS = 5
MAX_BACKOFF_SECONDS = 300

Deliver = Callable[[str, dict[str, Any]], None]

logger = logging.getLogger("alertfold.worker")


def dispatch_one(db: Database, deliver: Deliver) -> bool:
    timestamp = utcnow()
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT id, payload, attempts FROM outbox"
            " WHERE status IN ('pending', 'processing') AND due_at <= ?"
            " ORDER BY due_at, id LIMIT 1",
            (timestamp.isoformat(),),
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "UPDATE outbox SET status = 'processing', due_at = ? WHERE id = ?",
            ((timestamp + LEASE).isoformat(), row["id"]),
        )
        message_id: str = row["id"]
        payload = json.loads(row["payload"])
        attempts: int = row["attempts"]
    try:
        deliver(message_id, payload)
    except Exception:
        attempts += 1
        delay = timedelta(seconds=min(2**attempts, MAX_BACKOFF_SECONDS))
        status = "dead" if attempts >= MAX_ATTEMPTS else "pending"
        with db.transaction() as conn:
            conn.execute(
                "UPDATE outbox SET attempts = ?, status = ?, due_at = ?"
                " WHERE id = ? AND status = 'processing'",
                (attempts, status, (utcnow() + delay).isoformat(), message_id),
            )
        logger.exception(
            "delivery_failed",
            extra={"message_id": message_id, "attempts": attempts, "status": status},
        )
    else:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE outbox SET status = 'delivered', delivered_at = ?"
                " WHERE id = ? AND status = 'processing'",
                (utcnow().isoformat(), message_id),
            )
    return True


def log_delivery(message_id: str, payload: dict[str, Any]) -> None:
    logger.info("notification", extra={"message_id": message_id, "payload": payload})


def run(
    db: Database,
    stop: threading.Event,
    deliver: Deliver = log_delivery,
    interval: float = 1.0,
) -> None:
    """Dispatch in the calling thread until `stop` is set (the `alertfold worker` command)."""
    logger.info("worker_started", extra={"mode": "standalone", "interval": interval})
    while not stop.is_set():
        if not _dispatch_guarded(db, deliver):
            stop.wait(interval)
    logger.info("worker_stopped", extra={"mode": "standalone"})


async def run_embedded(
    db: Database,
    stop: asyncio.Event,
    deliver: Deliver = log_delivery,
    interval: float = 1.0,
) -> None:
    """Dispatch from the API event loop until `stop` is set.

    SQLite calls run in a thread so a slow delivery never blocks request
    handling. Shutdown waits for the message in flight instead of cancelling
    it, so a lease is never abandoned halfway through a write.
    """
    logger.info("worker_started", extra={"mode": "embedded", "interval": interval})
    while not stop.is_set():
        dispatched = await asyncio.to_thread(_dispatch_guarded, db, deliver)
        if not dispatched:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=interval)
    logger.info("worker_stopped", extra={"mode": "embedded"})


def _dispatch_guarded(db: Database, deliver: Deliver) -> bool:
    # A locked or briefly unavailable database must not end the loop; the
    # lease makes the next attempt safe.
    try:
        return dispatch_one(db, deliver)
    except sqlite3.Error:
        logger.exception("dispatch_failed")
        return False
