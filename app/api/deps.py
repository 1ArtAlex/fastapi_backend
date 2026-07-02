from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db.session import get_db


DbSession = Annotated[Session, Depends(get_db)]
CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=255,
        description="Client-generated key unique within the workspace",
    ),
]