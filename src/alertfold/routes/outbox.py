from fastapi import APIRouter

from ..db import record_audit, utcnow
from ..deps import DbDep
from ..errors import ApiError
from ..schemas import RequeueOut
from ..security import Admin

router = APIRouter(prefix="/v1/outbox", tags=["outbox"])


@router.post("/{message_id}/requeue")
def requeue(message_id: str, db: DbDep, principal: Admin) -> RequeueOut:
    timestamp = utcnow().isoformat()
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT status, incident_id FROM outbox WHERE id = ? AND tenant_id = ?",
            (message_id, principal.tenant_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "not_found", "Message not found")
        if row["status"] != "dead":
            raise ApiError(409, "conflict", "Only dead messages can be requeued")
        conn.execute(
            "UPDATE outbox SET status = 'pending', attempts = 0, due_at = ?, delivered_at = NULL"
            " WHERE id = ? AND tenant_id = ? AND status = 'dead'",
            (timestamp, message_id, principal.tenant_id),
        )
        record_audit(
            conn,
            principal.tenant_id,
            row["incident_id"],
            principal.role,
            "outbox_requeued",
            timestamp,
            message_id,
        )
    return RequeueOut(id=message_id, status="pending")
