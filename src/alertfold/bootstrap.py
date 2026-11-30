import logging
import sqlite3
import uuid

from .config import BootstrapSettings
from .db import Database
from .security import hash_token

logger = logging.getLogger("alertfold.bootstrap")


def insert_tenant(
    conn: sqlite3.Connection, name: str, admin_token: str, webhook_secret: str
) -> str:
    tenant_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO tenants (id, name, webhook_secret) VALUES (?, ?, ?)",
        (tenant_id, name, webhook_secret),
    )
    conn.execute(
        "INSERT INTO api_keys (token_hash, tenant_id, role) VALUES (?, ?, 'admin')",
        (hash_token(admin_token), tenant_id),
    )
    return tenant_id


def ensure_tenant(db: Database, bootstrap: BootstrapSettings) -> None:
    """Create the configured tenant and admin token unless they already exist.

    The tenant name is the key, so restarts and redeploys are no-ops. I never
    rotate the stored webhook secret from here: senders already sign with it.
    Logs carry names and ids only, never the token or the secret.
    """
    token_hash = hash_token(bootstrap.admin_token)
    with db.transaction() as conn:
        tenant = conn.execute(
            "SELECT id, webhook_secret FROM tenants WHERE name = ? ORDER BY rowid LIMIT 1",
            (bootstrap.tenant,),
        ).fetchone()
        key = conn.execute(
            "SELECT tenant_id FROM api_keys WHERE token_hash = ?", (token_hash,)
        ).fetchone()
        if key is not None and (tenant is None or key["tenant_id"] != tenant["id"]):
            logger.error("bootstrap_token_in_use", extra={"tenant": bootstrap.tenant})
            return
        if tenant is None:
            tenant_id = insert_tenant(
                conn, bootstrap.tenant, bootstrap.admin_token, bootstrap.webhook_secret
            )
            logger.info("bootstrap_tenant_created", extra={"tenant_id": tenant_id})
            return
        if tenant["webhook_secret"] != bootstrap.webhook_secret:
            logger.warning("bootstrap_webhook_secret_differs", extra={"tenant_id": tenant["id"]})
        if key is None:
            conn.execute(
                "INSERT INTO api_keys (token_hash, tenant_id, role) VALUES (?, ?, 'admin')",
                (token_hash, tenant["id"]),
            )
            logger.info("bootstrap_admin_token_added", extra={"tenant_id": tenant["id"]})
        else:
            logger.info("bootstrap_already_applied", extra={"tenant_id": tenant["id"]})
