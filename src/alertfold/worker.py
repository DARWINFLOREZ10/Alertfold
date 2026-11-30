"""Outbox dispatcher. Delivery is at least once; receivers must deduplicate by ID."""

import json
import logging
import time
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


def run(db: Database, interval: float = 1.0) -> None:
    while True:
        if not dispatch_one(db, log_delivery):
            time.sleep(interval)
