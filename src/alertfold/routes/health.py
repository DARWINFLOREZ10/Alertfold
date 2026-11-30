from fastapi import APIRouter

from ..deps import DbDep
from ..errors import ApiError

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(db: DbDep) -> dict[str, str]:
    if not db.is_ready():
        raise ApiError(503, "not_ready", "Database is unavailable or not migrated")
    return {"status": "ready"}
