from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth import Principal
from app.db.models import (
    ApprovalRequest, ApprovalStatus,
    AuditEntry, OutboxEvent)

from app.schemas.approval import (
    ApprovalCreate, ApprovalListResponse,
    ApprovalResponse, AuditResponse)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def approval_to_response(request: ApprovalRequest) -> ApprovalResponse:
    return ApprovalResponse(
        id=request.id,
        workspaceId=request.workspace_id,
        sourceType=request.source_type,
        sourceId=request.source_id,
        title=request.title,
        description=request.description,
        reviewerUserIds=list(request.reviewer_user_ids),
        createdByUserId=request.created_by_user_id,
        status=request.status,
        resolution=request.resolution,
        decidedByUserId=request.decided_by_user_id,
        createdAt=_as_utc(request.created_at),
        updatedAt=_as_utc(request.updated_at),
        finalizedAt=_as_utc(request.finalized_at),
        audit=[
            AuditResponse(
                id=entry.id,
                actorUserId=entry.actor_user_id,
                action=entry.action,
                fromStatus=entry.from_status,
                toStatus=entry.to_status,
                occurredAt=_as_utc(entry.occurred_at),
            )
            for entry in request.audit_entries
        ],
    )


def get_approval(
    db: Session, workspace_id: str, request_id: str, *, for_update: bool = False
) -> ApprovalRequest:
    statement = (
        select(ApprovalRequest)
        .options(selectinload(ApprovalRequest.audit_entries))
        .where(
            ApprovalRequest.workspace_id == workspace_id,
            ApprovalRequest.id == request_id,
        )
    )
    if for_update:
        statement = statement.with_for_update()
    request = db.scalar(statement)
    if request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Request not found",
        )
    return request


def list_approvals(
    db: Session,
    workspace_id: str,
    *,
    approval_status: ApprovalStatus | None,
    limit: int,
    offset: int,
) -> ApprovalListResponse:
    filters = [ApprovalRequest.workspace_id == workspace_id]
    if approval_status is not None:
        filters.append(ApprovalRequest.status == approval_status)

    total = (
        db.scalar(select(func.count()).select_from(ApprovalRequest).where(*filters))
        or 0
    )
    requests = db.scalars(
        select(ApprovalRequest)
        .options(selectinload(ApprovalRequest.audit_entries))
        .where(*filters)
        .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return ApprovalListResponse(
        items=[approval_to_response(item) for item in requests],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_approval(
    db: Session,
    principal: Principal,
    payload: ApprovalCreate,
) -> ApprovalRequest:
    request = ApprovalRequest(
        workspace_id=principal.workspace_id,
        source_type=payload.sourceType,
        source_id=payload.sourceId,
        title=payload.title,
        description=payload.description,
        reviewer_user_ids=payload.reviewerUserIds,
        created_by_user_id=principal.user_id,
        status=ApprovalStatus.PENDING,
    )
    db.add(request)
    db.flush()
    _record_mutation(
        db,
        request=request,
        actor_user_id=principal.user_id,
        action="created",
        from_status=None,
        to_status=ApprovalStatus.PENDING,
    )
    db.flush()
    db.expire(request, ["audit_entries"])
    return request


def finalize_approval(
    db: Session,
    *,
    principal: Principal,
    request_id: str,
    target_status: ApprovalStatus,
    resolution: dict[str, str],
) -> ApprovalRequest:
    request = get_approval(
        db, principal.workspace_id, request_id, for_update=True
    )
    if request.status != ApprovalStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Request is already final: {request.status.value}",
        )

    if target_status in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}:
        if principal.user_id not in request.reviewer_user_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned reviewer may approve or reject this request",
            )
    elif target_status == ApprovalStatus.CANCELLED:
        if principal.user_id != request.created_by_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the request creator may cancel this request",
            )
    else:
        raise ValueError(f"Unsupported target status: {target_status}")

    now = datetime.now(timezone.utc)
    request.status = target_status
    request.resolution = resolution
    request.decided_by_user_id = principal.user_id
    request.finalized_at = now
    request.updated_at = now
    _record_mutation(
        db,
        request=request,
        actor_user_id=principal.user_id,
        action={
            ApprovalStatus.APPROVED: "approved",
            ApprovalStatus.REJECTED: "rejected",
            ApprovalStatus.CANCELLED: "cancelled",
        }[target_status],
        from_status=ApprovalStatus.PENDING,
        to_status=target_status,
    )
    db.flush()
    db.expire(request, ["audit_entries"])
    return request


def _record_mutation(
    db: Session,
    *,
    request: ApprovalRequest,
    actor_user_id: str,
    action: str,
    from_status: ApprovalStatus | None,
    to_status: ApprovalStatus,
) -> None:
    db.add(
        AuditEntry(
            workspace_id=request.workspace_id,
            approval_request_id=request.id,
            actor_user_id=actor_user_id,
            action=action,
            from_status=from_status.value if from_status else None,
            to_status=to_status.value,
            details={"sourceType": request.source_type.value},
        )
    )
    db.add(
        OutboxEvent(
            workspace_id=request.workspace_id,
            aggregate_id=request.id,
            event_type=f"approval.request.{action}",
            actor_user_id=actor_user_id,
            payload={
                "approvalRequestId": request.id,
                "workspaceId": request.workspace_id,
                "status": to_status.value,
                "actorUserId": actor_user_id,
            },
        )
    )
