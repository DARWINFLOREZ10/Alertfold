import json
import logging
import secrets

from fastapi import APIRouter, Request

from ..bootstrap import insert_tenant
from ..config import Settings
from ..db import new_id
from ..deps import DbDep
from ..errors import ApiError
from ..schemas import SampleEvent, SandboxOut
from ..security import sign

SANDBOX_PREFIX = "sandbox-"

logger = logging.getLogger("alertfold.sandbox")
router = APIRouter(prefix="/v1/sandbox", tags=["sandbox"])


@router.post(
    "",
    status_code=201,
    summary="Create a sandbox tenant",
    description=(
        "Creates an isolated tenant with its own admin token, webhook secret and service, "
        "plus a sample event already signed with that secret. Paste `admin_token` into "
        "**Authorize**, then send `sample_event.body` to the events endpoint with "
        "`sample_event.signature` as the signature header. Sandboxes live until the demo "
        "instance restarts."
    ),
)
def create_sandbox(request: Request, db: DbDep) -> SandboxOut:
    settings: Settings = request.app.state.settings
    token = secrets.token_urlsafe(32)
    webhook_secret = secrets.token_urlsafe(32)
    service_id = new_id()
    with db.transaction() as conn:
        # Counting inside the write transaction keeps the cap exact under
        # concurrent requests, since BEGIN IMMEDIATE serializes writers.
        existing = conn.execute(
            "SELECT count(*) FROM tenants WHERE name LIKE ?", (SANDBOX_PREFIX + "%",)
        ).fetchone()[0]
        if existing >= settings.sandbox_limit:
            raise ApiError(429, "sandbox_full", "No sandbox slots left; try again later")
        tenant_id = insert_tenant(
            conn, SANDBOX_PREFIX + secrets.token_hex(4), token, webhook_secret
        )
        conn.execute(
            "INSERT INTO services (id, tenant_id, name) VALUES (?, ?, 'checkout')",
            (service_id, tenant_id),
        )
    body = json.dumps(
        {
            "external_id": "sample-1",
            "fingerprint": "checkout-latency",
            "title": "Checkout p95 latency above 2s",
            "severity": "high",
        },
        separators=(",", ":"),
    )
    logger.info("sandbox_created", extra={"tenant_id": tenant_id})
    return SandboxOut(
        tenant_id=tenant_id,
        admin_token=token,
        webhook_secret=webhook_secret,
        service_id=service_id,
        sample_event=SampleEvent(body=body, signature=sign(webhook_secret, body.encode())),
    )
