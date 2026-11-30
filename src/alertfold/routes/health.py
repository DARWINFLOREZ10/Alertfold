from fastapi import APIRouter

from ..deps import DbDep

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: DbDep) -> dict[str, str]:
    with db.connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
