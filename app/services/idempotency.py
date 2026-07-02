import hashlib
import json
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import IdempotencyRecord
from app.schemas.approval import ApprovalResponse


@dataclass
class IdempotencyClaim:
    record: IdempotencyRecord
    replay_body: dict[str, Any] | None = None
    replay_status: int | None = None

    @property
    def is_replay(self) -> bool:
        return self.replay_body is not None


def _request_hash(operation: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"operation": operation, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def claim_idempotency(
    db: Session,
    *,
    workspace_id: str,
    key: str,
    operation: str,
    payload: dict[str, Any],
) -> IdempotencyClaim:
    digest = _request_hash(operation, payload)
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.workspace_id == workspace_id,
            IdempotencyRecord.key == key,
        )
    )
    if existing is not None:
        return _validate_existing_claim(existing, operation, digest)

    record = IdempotencyRecord(
        workspace_id=workspace_id,
        key=key,
        operation=operation,
        request_hash=digest,
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.workspace_id == workspace_id,
                IdempotencyRecord.key == key,
            )
        )
        if existing is None:
            raise
        return _validate_existing_claim(existing, operation, digest)
    return IdempotencyClaim(record=record)


def _validate_existing_claim(
    record: IdempotencyRecord, operation: str, digest: str
) -> IdempotencyClaim:
    if record.operation != operation or record.request_hash != digest:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used for a different request",
        )
    if record.response_body is None or record.status_code is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The request with this Idempotency-Key is still being processed",
        )
    return IdempotencyClaim(
        record=record,
        replay_body=record.response_body,
        replay_status=record.status_code,
    )


def save_idempotent_response(
    claim: IdempotencyClaim, response: ApprovalResponse, status_code: int
) -> dict[str, Any]:
    body = response.model_dump(mode="json")
    claim.record.response_body = body
    claim.record.status_code = status_code
    return body
