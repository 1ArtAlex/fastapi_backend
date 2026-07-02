from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine, get_db
from app.db import models  # noqa: F401
from app.main import app


@pytest.fixture
def client(tmp_path) -> Generator[TestClient, None, None]:
    database_path = tmp_path / "test.db"
    engine = build_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        test_client.test_session = test_session
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def auth_headers():
    def make(
        *,
        workspace: str = "ws_1",
        user: str = "usr_1",
        actions: str = "approval:read,approval:create,approval:decide,approval:cancel",
        idempotency_key: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "X-Workspace-Id": workspace,
            "X-User-Id": user,
            "X-Actions": actions,
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    return make


@pytest.fixture
def approval_payload() -> dict:
    return {
        "sourceType": "publication",
        "sourceId": "pub_123",
        "title": "Instagram reel draft",
        "description": "Needs final approval",
        "reviewerUserIds": ["usr_1", "usr_2"],
    }
