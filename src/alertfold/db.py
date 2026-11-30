import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

# Each entry is applied once, in order, and recorded in PRAGMA user_version.
# Statements stay idempotent so databases created before versioning upgrade
# cleanly to version 1.
MIGRATIONS: tuple[str, ...] = (
    """
CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, webhook_secret TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
  token_hash TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
  role TEXT NOT NULL CHECK(role IN ('viewer','responder','admin'))
);
CREATE TABLE IF NOT EXISTS services (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
  name TEXT NOT NULL, UNIQUE(tenant_id, name)
);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
  service_id TEXT NOT NULL REFERENCES services(id), external_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL, payload TEXT NOT NULL, received_at TEXT NOT NULL,
  UNIQUE(tenant_id, external_id)
);
CREATE TABLE IF NOT EXISTS incidents (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
  service_id TEXT NOT NULL REFERENCES services(id), fingerprint TEXT NOT NULL,
  title TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident
  ON incidents(tenant_id, service_id, fingerprint)
  WHERE status != 'resolved';
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
  incident_id TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  occurred_at TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, incident_id TEXT NOT NULL,
  kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0, due_at TEXT NOT NULL,
  created_at TEXT NOT NULL, delivered_at TEXT
);
""",
)
SCHEMA_VERSION = len(MIGRATIONS)


def schema_version(conn: sqlite3.Connection) -> int:
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    def migrate(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            current = schema_version(conn)
            for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
                conn.executescript(
                    f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version={version};\nCOMMIT;"
                )

    def is_ready(self) -> bool:
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1")
                return schema_version(conn) == SCHEMA_VERSION
        except sqlite3.Error:
            return False

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise


def record_audit(
    conn: sqlite3.Connection,
    tenant_id: str,
    incident_id: str,
    actor: str,
    action: str,
    occurred_at: str,
    detail: str = "",
) -> None:
    conn.execute(
        "INSERT INTO audit (tenant_id, incident_id, actor, action, occurred_at, detail)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (tenant_id, incident_id, actor, action, occurred_at, detail),
    )


def enqueue_notification(
    conn: sqlite3.Connection, tenant_id: str, incident_id: str, kind: str, created_at: str
) -> None:
    conn.execute(
        "INSERT INTO outbox (id, tenant_id, incident_id, kind, payload, status, attempts,"
        " due_at, created_at) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?)",
        (
            new_id(),
            tenant_id,
            incident_id,
            kind,
            json.dumps({"incident_id": incident_id}),
            created_at,
            created_at,
        ),
    )
