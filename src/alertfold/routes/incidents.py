from typing import Annotated

from fastapi import APIRouter, Query

from ..db import Database, enqueue_notification, record_audit, utcnow
from ..deps import DbDep
from ..errors import ApiError
from ..schemas import AuditEntry, IncidentOut, IncidentStatus, TransitionIn, TransitionOut
from ..security import Principal, Responder, Viewer

router = APIRouter(prefix="/v1/incidents", tags=["incidents"])


@router.get("")
def list_incidents(
    db: DbDep,
    principal: Viewer,
    status: IncidentStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[IncidentOut]:
    query = (
        "SELECT id, service_id, title, severity, status, version, created_at, updated_at"
        " FROM incidents WHERE tenant_id = ?"
    )
    args: list[str | int] = [principal.tenant_id]
    if status:
        query += " AND status = ?"
        args.append(status)
    query += " ORDER BY created_at DESC, id DESC LIMIT ?"
    args.append(limit)
    with db.connect() as conn:
        rows = conn.execute(query, args).fetchall()
    return [IncidentOut(**row) for row in rows]


@router.post("/{incident_id}/acknowledge")
def acknowledge(
    incident_id: str, body: TransitionIn, db: DbDep, principal: Responder
) -> TransitionOut:
    return transition(
        db, principal, incident_id, body.version, "acknowledge", "open", "acknowledged"
    )


@router.post("/{incident_id}/resolve")
def resolve(incident_id: str, body: TransitionIn, db: DbDep, principal: Responder) -> TransitionOut:
    return transition(
        db, principal, incident_id, body.version, "resolve", "acknowledged", "resolved"
    )


@router.get("/{incident_id}/audit")
def audit(incident_id: str, db: DbDep, principal: Viewer) -> list[AuditEntry]:
    with db.connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM incidents WHERE id = ? AND tenant_id = ?",
            (incident_id, principal.tenant_id),
        ).fetchone()
        if not exists:
            raise ApiError(404, "not_found", "Incident not found")
        rows = conn.execute(
            "SELECT actor, action, occurred_at, detail FROM audit"
            " WHERE incident_id = ? AND tenant_id = ? ORDER BY id",
            (incident_id, principal.tenant_id),
        ).fetchall()
    return [AuditEntry(**row) for row in rows]


def transition(
    db: Database,
    principal: Principal,
    incident_id: str,
    version: int,
    action: str,
    source: IncidentStatus,
    target: IncidentStatus,
) -> TransitionOut:
    timestamp = utcnow().isoformat()
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT status, version FROM incidents WHERE id = ? AND tenant_id = ?",
            (incident_id, principal.tenant_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "Incident not found")
        if row["version"] != version or row["status"] != source:
            raise ApiError(409, "conflict", "Incident changed; reload before retrying")
        conn.execute(
            "UPDATE incidents SET status = ?, version = version + 1, updated_at = ?"
            " WHERE id = ? AND tenant_id = ?",
            (target, timestamp, incident_id, principal.tenant_id),
        )
        record_audit(conn, principal.tenant_id, incident_id, principal.role, action, timestamp)
        enqueue_notification(
            conn, principal.tenant_id, incident_id, f"incident_{target}", timestamp
        )
    return TransitionOut(id=incident_id, status=target, version=version + 1)
