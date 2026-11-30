import sqlite3

from fastapi import APIRouter

from ..db import new_id
from ..deps import DbDep
from ..errors import ApiError
from ..schemas import ServiceIn, ServiceOut
from ..security import Admin, Viewer

router = APIRouter(prefix="/v1/services", tags=["services"])


@router.post("", status_code=201)
def create_service(body: ServiceIn, db: DbDep, principal: Admin) -> ServiceOut:
    service_id = new_id()
    try:
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO services (id, tenant_id, name) VALUES (?, ?, ?)",
                (service_id, principal.tenant_id, body.name),
            )
    except sqlite3.IntegrityError as exc:
        raise ApiError(409, "conflict", "Service name already exists") from exc
    return ServiceOut(id=service_id, name=body.name)


@router.get("")
def list_services(db: DbDep, principal: Viewer) -> list[ServiceOut]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, name FROM services WHERE tenant_id = ? ORDER BY name",
            (principal.tenant_id,),
        ).fetchall()
    return [ServiceOut(**row) for row in rows]
