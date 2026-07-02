from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel, ConfigDict, Field,
    StringConstraints, field_validator)

from app.db.models import ApprovalStatus, SourceType


NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Identifier = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApprovalCreate(StrictModel):
    sourceType: SourceType
    sourceId: Annotated[NonBlank, StringConstraints(max_length=255)]
    title: Annotated[NonBlank, StringConstraints(max_length=500)]
    description: Annotated[str | None, StringConstraints(max_length=10_000)] = None
    reviewerUserIds: list[Identifier] = Field(min_length=1, max_length=100)

    @field_validator("reviewerUserIds")
    @classmethod
    def reviewers_must_be_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("reviewerUserIds must not contain duplicates")
        return value


class ApproveRequest(StrictModel):
    comment: Annotated[NonBlank, StringConstraints(max_length=2000)]


class RejectRequest(StrictModel):
    reason: Annotated[NonBlank, StringConstraints(max_length=2000)]


class CancelRequest(StrictModel):
    reason: Annotated[NonBlank, StringConstraints(max_length=2000)]


class AuditResponse(BaseModel):
    id: str
    actorUserId: str
    action: Literal["created", "approved", "rejected", "cancelled"] | str
    fromStatus: str | None
    toStatus: str
    occurredAt: datetime


class ApprovalResponse(BaseModel):
    id: str
    workspaceId: str
    sourceType: SourceType
    sourceId: str
    title: str
    description: str | None
    reviewerUserIds: list[str]
    createdByUserId: str
    status: ApprovalStatus
    resolution: dict[str, str] | None
    decidedByUserId: str | None
    createdAt: datetime
    updatedAt: datetime
    finalizedAt: datetime | None
    audit: list[AuditResponse] = Field(default_factory=list)


class ApprovalListResponse(BaseModel):
    items: list[ApprovalResponse]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    status: Literal["ok"]
