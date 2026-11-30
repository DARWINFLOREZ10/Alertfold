import hashlib
import hmac
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .deps import DbDep
from .errors import ApiError
from .schemas import Role

SIGNATURE_HEADER = "X-Alertfold-Signature"

# auto_error=False keeps the 401 in my error shape instead of FastAPI's 403.
# Declaring the scheme is what gives /docs its Authorize button.
bearer = HTTPBearer(auto_error=False, description="Admin, responder or viewer API token")


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    role: Role


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def signature_matches(secret: str, body: bytes, signature: str) -> bool:
    return hmac.compare_digest(sign(secret, body), signature)


def current_principal(
    db: DbDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if credentials is None:
        raise ApiError(401, "unauthorized", "Bearer token required", {"WWW-Authenticate": "Bearer"})
    token = credentials.credentials
    with db.connect() as conn:
        row = conn.execute(
            "SELECT tenant_id, role FROM api_keys WHERE token_hash = ?", (hash_token(token),)
        ).fetchone()
    if row is None:
        raise ApiError(401, "invalid_token", "Invalid token", {"WWW-Authenticate": "Bearer"})
    return Principal(tenant_id=row["tenant_id"], role=Role(row["role"]))


def require_role(required: Role) -> Callable[[Principal], Principal]:
    def checker(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not principal.role.allows(required):
            raise ApiError(403, "forbidden", "Insufficient role")
        return principal

    return checker


Viewer = Annotated[Principal, Depends(require_role(Role.VIEWER))]
Responder = Annotated[Principal, Depends(require_role(Role.RESPONDER))]
Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]
