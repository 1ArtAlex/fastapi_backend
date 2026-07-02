from sqlalchemy import func, select

from app.db.models import (
    ApprovalRequest, AuditEntry,
    IdempotencyRecord, OutboxEvent)


BASE = "/api/v1/workspaces"


def create_request(client, auth_headers, approval_payload, *, key="create-key-0001"):
    return client.post(
        f"{BASE}/ws_1/approval-requests",
        json=approval_payload,
        headers=auth_headers(idempotency_key=key),
    )


def test_health_and_readiness_do_not_require_auth(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ok"}


def test_create_get_and_list_request(client, auth_headers, approval_payload):
    created = create_request(client, auth_headers, approval_payload)

    assert created.status_code == 201
    assert created.headers["Idempotent-Replayed"] == "false"
    body = created.json()
    assert body["workspaceId"] == "ws_1"
    assert body["status"] == "pending"
    assert body["reviewerUserIds"] == ["usr_1", "usr_2"]
    assert body["audit"][0]["action"] == "created"

    fetched = client.get(
        f"{BASE}/ws_1/approval-requests/{body['id']}",
        headers=auth_headers(actions="approval:read"),
    )
    assert fetched.status_code == 200
    assert fetched.json() == body

    listed = client.get(
        f"{BASE}/ws_1/approval-requests?status=pending&limit=10&offset=0",
        headers=auth_headers(actions="approval:read"),
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == body["id"]


def test_create_is_idempotent_and_rejects_key_reuse(
    client, auth_headers, approval_payload
):
    first = create_request(client, auth_headers, approval_payload)
    replay = create_request(client, auth_headers, approval_payload)
    different = dict(approval_payload, title="A different request")
    conflict = create_request(client, auth_headers, different)

    assert replay.status_code == 201
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json() == first.json()
    assert conflict.status_code == 409

    with client.test_session() as db:
        assert db.scalar(select(func.count()).select_from(ApprovalRequest)) == 1
        assert db.scalar(select(func.count()).select_from(AuditEntry)) == 1
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1
        assert db.scalar(select(func.count()).select_from(IdempotencyRecord)) == 1


def test_workspace_isolation_and_auth_actions(client, auth_headers, approval_payload):
    created = create_request(client, auth_headers, approval_payload).json()

    mismatch = client.get(
        f"{BASE}/ws_1/approval-requests",
        headers=auth_headers(workspace="ws_2", actions="approval:read"),
    )
    assert mismatch.status_code == 403

    hidden = client.get(
        f"{BASE}/ws_2/approval-requests/{created['id']}",
        headers=auth_headers(workspace="ws_2", actions="approval:read"),
    )
    assert hidden.status_code == 404

    missing_action = client.get(
        f"{BASE}/ws_1/approval-requests",
        headers=auth_headers(actions="approval:create"),
    )
    assert missing_action.status_code == 403


def test_reviewer_can_approve_once_and_decision_is_idempotent(
    client, auth_headers, approval_payload
):
    request_id = create_request(client, auth_headers, approval_payload).json()["id"]
    url = f"{BASE}/ws_1/approval-requests/{request_id}/approve"
    headers = auth_headers(
        user="usr_2",
        actions="approval:decide",
        idempotency_key="approve-key-0001",
    )
    first = client.post(url, json={"comment": "Approved"}, headers=headers)
    replay = client.post(url, json={"comment": "Approved"}, headers=headers)

    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    assert first.json()["decidedByUserId"] == "usr_2"
    assert [entry["action"] for entry in first.json()["audit"]] == [
        "created",
        "approved",
    ]
    assert replay.status_code == 200
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json() == first.json()

    second_decision = client.post(
        f"{BASE}/ws_1/approval-requests/{request_id}/reject",
        json={"reason": "Changed my mind"},
        headers=auth_headers(
            user="usr_1",
            actions="approval:decide",
            idempotency_key="reject-key-0001",
        ),
    )
    assert second_decision.status_code == 409
    assert "already final" in second_decision.json()["detail"]

    with client.test_session() as db:
        assert db.scalar(select(func.count()).select_from(AuditEntry)) == 2
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 2


def test_reviewer_can_reject_request(client, auth_headers, approval_payload):
    request_id = create_request(
        client, auth_headers, approval_payload, key="create-for-reject-1"
    ).json()["id"]
    rejected = client.post(
        f"{BASE}/ws_1/approval-requests/{request_id}/reject",
        json={"reason": "Brand tone is wrong"},
        headers=auth_headers(
            user="usr_2",
            actions="approval:decide",
            idempotency_key="reject-success-001",
        ),
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["resolution"] == {"reason": "Brand tone is wrong"}
    assert rejected.json()["audit"][-1]["action"] == "rejected"


def test_only_assigned_reviewer_can_decide(client, auth_headers, approval_payload):
    request_id = create_request(client, auth_headers, approval_payload).json()["id"]
    response = client.post(
        f"{BASE}/ws_1/approval-requests/{request_id}/reject",
        json={"reason": "No"},
        headers=auth_headers(
            user="usr_outsider",
            actions="approval:decide",
            idempotency_key="outsider-key-001",
        ),
    )
    assert response.status_code == 403


def test_only_creator_can_cancel(client, auth_headers, approval_payload):
    request_id = create_request(client, auth_headers, approval_payload).json()["id"]
    forbidden = client.post(
        f"{BASE}/ws_1/approval-requests/{request_id}/cancel",
        json={"reason": "Draft removed"},
        headers=auth_headers(
            user="usr_2",
            actions="approval:cancel",
            idempotency_key="cancel-key-0001",
        ),
    )
    assert forbidden.status_code == 403

    cancelled = client.post(
        f"{BASE}/ws_1/approval-requests/{request_id}/cancel",
        json={"reason": "Draft removed"},
        headers=auth_headers(
            user="usr_1",
            actions="approval:cancel",
            idempotency_key="cancel-key-0002",
        ),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"


def test_idempotency_key_cannot_replay_another_users_response(
    client, auth_headers, approval_payload
):
    first = create_request(
        client,
        auth_headers,
        approval_payload,
        key="actor-scoped-key-1",
    )
    second = client.post(
        f"{BASE}/ws_1/approval-requests",
        json=approval_payload,
        headers=auth_headers(
            user="usr_2",
            actions="approval:create",
            idempotency_key="actor-scoped-key-1",
        ),
    )

    assert first.status_code == 201
    assert second.status_code == 409
    assert first.json()["id"] not in second.text


def test_unknown_sensitive_fields_are_not_accepted(
    client, auth_headers, approval_payload
):
    payload = dict(approval_payload, token="must-not-be-accepted")
    response = create_request(client, auth_headers, payload)
    assert response.status_code == 422
    assert "must-not-be-accepted" not in response.text


def test_outbox_payload_contains_only_integration_metadata(
    client, auth_headers, approval_payload
):
    secret_marker = "private-provider-token"
    payload = dict(approval_payload, description=secret_marker)
    created = create_request(client, auth_headers, payload)
    assert created.status_code == 201

    with client.test_session() as db:
        event = db.scalar(select(OutboxEvent))
        encoded = str(event.payload)
        assert secret_marker not in encoded
        assert set(event.payload) == {
            "approvalRequestId",
            "workspaceId",
            "status",
            "actorUserId",
        }


def test_validation_and_missing_idempotency_header(
    client, auth_headers, approval_payload
):
    duplicate_reviewers = dict(
        approval_payload, reviewerUserIds=["usr_1", "usr_1"]
    )
    invalid = client.post(
        f"{BASE}/ws_1/approval-requests",
        json=duplicate_reviewers,
        headers=auth_headers(idempotency_key="validation-key-1"),
    )
    assert invalid.status_code == 422

    missing_key = client.post(
        f"{BASE}/ws_1/approval-requests",
        json=approval_payload,
        headers=auth_headers(),
    )
    assert missing_key.status_code == 422


def test_unsupported_action_is_not_reflected(client, auth_headers):
    secret_marker = "credential-like-unsupported-action"
    response = client.get(
        f"{BASE}/ws_1/approval-requests",
        headers=auth_headers(actions=secret_marker),
    )
    assert response.status_code == 401
    assert secret_marker not in response.text
