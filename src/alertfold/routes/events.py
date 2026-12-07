import logging
from typing import Annotated

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from ..db import Database, enqueue_notification, new_id, record_audit, utcnow
from ..deps import DbDep
from ..errors import ApiError
from ..schemas import EventAccepted, EventIn
from ..security import SIGNATURE_HEADER, signature_matches

MAX_EVENT_BYTES = 64 * 1024

logger = logging.getLogger("alertfold.events")
router = APIRouter(prefix="/v1/services", tags=["events"])


@router.post(
    "/{service_id}/events",
    status_code=202,
    response_model=EventAccepted,
    response_model_exclude_none=True,
    # The handler reads the raw body to verify the signature, so FastAPI cannot
    # infer the request schema. Declaring it lets /docs send an event.
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": EventIn.model_json_schema()}},
        }
    },
)
async def ingest_event(
    service_id: str,
    request: Request,
    db: DbDep,
    signature: Annotated[str, Header(alias=SIGNATURE_HEADER)] = "",
) -> EventAccepted:
    raw = await read_capped(request, MAX_EVENT_BYTES)
    return await run_in_threadpool(record_event, db, service_id, raw, signature)


async def read_capped(request: Request, limit: int) -> bytes:
    # The cap applies before the signature check, so an unauthenticated caller
    # cannot make me buffer an arbitrary body.
    too_large = ApiError(413, "payload_too_large", "Event body too large")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise too_large
    return bytes(body)


def record_event(db: Database, service_id: str, raw: bytes, signature: str) -> EventAccepted:
    with db.connect() as conn:
        tenant = conn.execute(
            "SELECT t.id, t.webhook_secret FROM services s"
            " JOIN tenants t ON t.id = s.tenant_id WHERE s.id = ?",
            (service_id,),
        ).fetchone()
    if tenant is None:
        raise ApiError(404, "not_found", "Service not found")
    if not signature_matches(tenant["webhook_secret"], raw, signature):
        raise ApiError(401, "invalid_signature", "Invalid signature")
    try:
        event = EventIn.model_validate_json(raw)
    except ValidationError as exc:
        raise ApiError(422, "invalid_event", "Invalid event") from exc

    tenant_id: str = tenant["id"]
    timestamp = utcnow().isoformat()
    event_id = new_id()
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM events WHERE tenant_id = ? AND external_id = ?",
            (tenant_id, event.external_id),
        ).fetchone()
        if existing:
            return EventAccepted(event_id=existing["id"], duplicate=True)
        conn.execute(
            "INSERT INTO events (id, tenant_id, service_id, external_id, fingerprint, payload,"
            " received_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                tenant_id,
                service_id,
                event.external_id,
                event.fingerprint,
                raw.decode(),
                timestamp,
            ),
        )
        incident = conn.execute(
            "SELECT id FROM incidents WHERE tenant_id = ? AND service_id = ? AND fingerprint = ?"
            " AND status != 'resolved'",
            (tenant_id, service_id, event.fingerprint),
        ).fetchone()
        if incident:
            incident_id: str = incident["id"]
            action = "event_attached"
        else:
            incident_id = new_id()
            conn.execute(
                "INSERT INTO incidents (id, tenant_id, service_id, fingerprint, title, severity,"
                " status, version, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'open', 1, ?, ?)",
                (
                    incident_id,
                    tenant_id,
                    service_id,
                    event.fingerprint,
                    event.title,
                    event.severity,
                    timestamp,
                    timestamp,
                ),
            )
            enqueue_notification(conn, tenant_id, incident_id, "incident_opened", timestamp)
            action = "opened"
        record_audit(conn, tenant_id, incident_id, "webhook", action, timestamp, event.external_id)
    logger.info(
        "event_recorded",
        extra={"tenant_id": tenant_id, "incident_id": incident_id, "action": action},
    )
    return EventAccepted(event_id=event_id, incident_id=incident_id, duplicate=False)
