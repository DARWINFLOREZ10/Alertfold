from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["low", "medium", "high", "critical"]
IncidentStatus = Literal["open", "acknowledged", "resolved"]


class Role(StrEnum):
    # Declaration order is the privilege order.
    VIEWER = "viewer"
    RESPONDER = "responder"
    ADMIN = "admin"

    def allows(self, required: "Role") -> bool:
        members = list(Role)
        return members.index(self) >= members.index(required)


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ServiceOut(BaseModel):
    id: str
    name: str


class EventIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=120)
    fingerprint: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    severity: Severity


class EventAccepted(BaseModel):
    event_id: str
    incident_id: str | None = None
    duplicate: bool


class IncidentOut(BaseModel):
    id: str
    service_id: str
    title: str
    severity: Severity
    status: IncidentStatus
    version: int
    created_at: str
    updated_at: str


class TransitionIn(BaseModel):
    version: int = Field(ge=1)


class TransitionOut(BaseModel):
    id: str
    status: IncidentStatus
    version: int


class AuditEntry(BaseModel):
    actor: str
    action: str
    occurred_at: str
    detail: str


class RequeueOut(BaseModel):
    id: str
    status: Literal["pending"]


class SampleEvent(BaseModel):
    body: str
    signature: str


class SandboxOut(BaseModel):
    tenant_id: str
    admin_token: str
    webhook_secret: str
    service_id: str
    sample_event: SampleEvent


class ErrorDetail(BaseModel):
    location: list[str | int]
    message: str


class ErrorInfo(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] | None = None


class ErrorOut(BaseModel):
    error: ErrorInfo
