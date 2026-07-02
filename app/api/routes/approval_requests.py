from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, DbSession, IdempotencyKey
from app.auth import Principal
from app.db.models import ApprovalStatus
from app.schemas.approval import (
    ApprovalCreate, ApprovalListResponse,
    ApprovalResponse, ApproveRequest,
    CancelRequest, RejectRequest)

from app.services.approval import (
    approval_to_response, create_approval,
    finalize_approval, get_approval,
    list_approvals)
from app.services.idempotency import (
    claim_idempotency,
    save_idempotent_response)


router = APIRouter(tags=["approval requests"])


@router.post(
    "",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_request(
    workspace_id: str,
    payload: ApprovalCreate,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    principal: CurrentPrincipal,
    response: Response,
):
    principal.require_workspace(workspace_id)
    principal.require_action("approval:create")
    claim = claim_idempotency(
        db,
        workspace_id=workspace_id,
        key=idempotency_key,
        operation="create",
        payload={
            "actorUserId": principal.user_id,
            "request": payload.model_dump(mode="json"),
        },
    )
    if claim.is_replay:
        return JSONResponse(
            content=claim.replay_body,
            status_code=claim.replay_status,
            headers={"Idempotent-Replayed": "true"},
        )

    request = create_approval(db, principal, payload)
    result = approval_to_response(request)
    save_idempotent_response(claim, result, status.HTTP_201_CREATED)
    db.commit()
    response.headers["Idempotent-Replayed"] = "false"
    return result


@router.get("", response_model=ApprovalListResponse)
def list_requests(
    workspace_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
    approval_status: Annotated[
        ApprovalStatus | None, Query(alias="status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApprovalListResponse:
    principal.require_workspace(workspace_id)
    principal.require_action("approval:read")
    return list_approvals(
        db,
        workspace_id,
        approval_status=approval_status,
        limit=limit,
        offset=offset,
    )


@router.get("/{request_id}", response_model=ApprovalResponse)
def get_request(
    workspace_id: str,
    request_id: str,
    db: DbSession,
    principal: CurrentPrincipal,
) -> ApprovalResponse:
    principal.require_workspace(workspace_id)
    principal.require_action("approval:read")
    return approval_to_response(get_approval(db, workspace_id, request_id))


@router.post("/{request_id}/approve", response_model=ApprovalResponse)
def approve_request(
    workspace_id: str,
    request_id: str,
    payload: ApproveRequest,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    principal: CurrentPrincipal,
):
    return _finalize(
        db=db,
        principal=principal,
        workspace_id=workspace_id,
        request_id=request_id,
        idempotency_key=idempotency_key,
        operation="approve",
        target_status=ApprovalStatus.APPROVED,
        resolution={"comment": payload.comment},
    )


@router.post("/{request_id}/reject", response_model=ApprovalResponse)
def reject_request(
    workspace_id: str,
    request_id: str,
    payload: RejectRequest,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    principal: CurrentPrincipal,
):
    return _finalize(
        db=db,
        principal=principal,
        workspace_id=workspace_id,
        request_id=request_id,
        idempotency_key=idempotency_key,
        operation="reject",
        target_status=ApprovalStatus.REJECTED,
        resolution={"reason": payload.reason},
    )


@router.post("/{request_id}/cancel", response_model=ApprovalResponse)
def cancel_request(
    workspace_id: str,
    request_id: str,
    payload: CancelRequest,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    principal: CurrentPrincipal,
):
    return _finalize(
        db=db,
        principal=principal,
        workspace_id=workspace_id,
        request_id=request_id,
        idempotency_key=idempotency_key,
        operation="cancel",
        target_status=ApprovalStatus.CANCELLED,
        resolution={"reason": payload.reason},
    )


def _finalize(
    *,
    db: Session,
    principal: Principal,
    workspace_id: str,
    request_id: str,
    idempotency_key: str,
    operation: str,
    target_status: ApprovalStatus,
    resolution: dict[str, str],
):
    principal.require_workspace(workspace_id)
    principal.require_action(
        "approval:cancel"
        if target_status == ApprovalStatus.CANCELLED
        else "approval:decide"
    )
    claim = claim_idempotency(
        db,
        workspace_id=workspace_id,
        key=idempotency_key,
        operation=operation,
        payload={
            "actorUserId": principal.user_id,
            "requestId": request_id,
            **resolution,
        },
    )
    if claim.is_replay:
        return JSONResponse(
            content=claim.replay_body,
            status_code=claim.replay_status,
            headers={"Idempotent-Replayed": "true"},
        )

    request = finalize_approval(
        db,
        principal=principal,
        request_id=request_id,
        target_status=target_status,
        resolution=resolution,
    )
    result = approval_to_response(request)
    save_idempotent_response(claim, result, status.HTTP_200_OK)
    db.commit()
    return JSONResponse(
        content=result.model_dump(mode="json"),
        status_code=status.HTTP_200_OK,
        headers={"Idempotent-Replayed": "false"},
    )
