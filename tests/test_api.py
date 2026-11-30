import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from alertfold.app import create_app
from alertfold.config import Settings


@pytest.fixture
def context(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "test.db")))
    db = app.state.db
    with db.transaction() as conn:
        conn.execute("INSERT INTO tenants VALUES (?,?,?)", ("t1", "One", "secret-one"))
        conn.execute("INSERT INTO tenants VALUES (?,?,?)", ("t2", "Two", "secret-two"))
        for tenant, role in [("t1", "admin"), ("t2", "viewer")]:
            conn.execute(
                "INSERT INTO api_keys VALUES (?,?,?)",
                (hashlib.sha256((tenant + role).encode()).hexdigest(), tenant, role),
            )
        conn.execute("INSERT INTO services VALUES (?,?,?)", ("s1", "t1", "Payments"))
    with TestClient(app) as client:
        yield client, db


def auth(tenant="t1", role="admin"):
    return {"Authorization": f"Bearer {tenant}{role}"}


def ingest(client, external_id="e1", fingerprint="payment-errors", secret="secret-one"):
    event = {
        "external_id": external_id,
        "fingerprint": fingerprint,
        "title": "Payment failures",
        "severity": "high",
    }
    raw = json.dumps(event).encode()
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(
        "/v1/services/s1/events",
        content=raw,
        headers={"X-Alertfold-Signature": signature, "Content-Type": "application/json"},
    )


def test_signed_ingest_deduplicates_and_groups(context):
    client, db = context
    first = ingest(client).json()
    assert first["duplicate"] is False
    assert ingest(client).json()["duplicate"] is True
    second = ingest(client, external_id="e2").json()
    assert first["incident_id"] == second["incident_id"]
    assert len(client.get("/v1/incidents", headers=auth()).json()) == 1
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM outbox").fetchone()[0] == 1


def test_auth_tenant_isolation_and_state_conflict(context):
    client, _ = context
    assert (
        client.post(
            "/v1/services/s1/events", json={}, headers={"X-Alertfold-Signature": "bad"}
        ).status_code
        == 401
    )
    incident_id = ingest(client).json()["incident_id"]
    assert client.get("/v1/incidents", headers=auth("t2", "viewer")).json() == []
    assert (
        client.get(f"/v1/incidents/{incident_id}/audit", headers=auth("t2", "viewer")).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/incidents/{incident_id}/acknowledge",
            headers=auth("t2", "viewer"),
            json={"version": 1},
        ).status_code
        == 403
    )
    response = client.post(
        f"/v1/incidents/{incident_id}/acknowledge", headers=auth(), json={"version": 1}
    )
    assert response.status_code == 200
    assert response.json()["version"] == 2
    assert (
        client.post(
            f"/v1/incidents/{incident_id}/resolve", headers=auth(), json={"version": 1}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/v1/incidents/{incident_id}/resolve", headers=auth(), json={"version": 2}
        ).status_code
        == 200
    )
    assert ingest(client, external_id="e3").json()["incident_id"] != incident_id


def test_requeue_dead_letter_is_tenant_scoped_and_body_is_capped(context):
    client, db = context
    ingest(client)
    with db.connect() as conn:
        message_id = conn.execute("SELECT id FROM outbox").fetchone()[0]
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET status='dead', attempts=5 WHERE id=?", (message_id,))
        conn.execute(
            "INSERT INTO api_keys VALUES (?,?,?)",
            (hashlib.sha256(b"t2admin").hexdigest(), "t2", "admin"),
        )
    assert (
        client.post(f"/v1/outbox/{message_id}/requeue", headers=auth("t2", "viewer")).status_code
        == 403
    )
    assert (
        client.post(
            f"/v1/outbox/{message_id}/requeue", headers={"Authorization": "Bearer t2admin"}
        ).status_code
        == 404
    )
    response = client.post(f"/v1/outbox/{message_id}/requeue", headers=auth())
    assert response.status_code == 200
    assert response.json() == {"id": message_id, "status": "pending"}
    from alertfold.worker import dispatch_one

    assert dispatch_one(db, lambda _message_id, _payload: None)
    with db.connect() as conn:
        assert (
            conn.execute("SELECT status FROM outbox WHERE id=?", (message_id,)).fetchone()[0]
            == "delivered"
        )
        assert (
            conn.execute("SELECT action FROM audit WHERE detail=?", (message_id,)).fetchone()[0]
            == "outbox_requeued"
        )
    assert client.post(f"/v1/outbox/{message_id}/requeue", headers=auth()).status_code == 409

    oversized = b"x" * 65537
    capped = client.post(
        "/v1/services/s1/events",
        content=oversized,
        headers={"X-Alertfold-Signature": "sha256=00", "Content-Type": "application/json"},
    )
    assert capped.status_code == 413
    at_limit = client.post(
        "/v1/services/s1/events",
        content=b"y" * 65536,
        headers={"X-Alertfold-Signature": "sha256=00", "Content-Type": "application/json"},
    )
    assert at_limit.status_code == 401


def test_service_permissions(context):
    client, _ = context
    assert (
        client.post(
            "/v1/services", json={"name": "Billing"}, headers=auth("t2", "viewer")
        ).status_code
        == 403
    )
    assert client.post("/v1/services", json={"name": "Billing"}, headers=auth()).status_code == 201
    assert client.post("/v1/services", json={"name": "Billing"}, headers=auth()).status_code == 409


def test_errors_share_one_shape(context):
    client, _ = context
    missing_token = client.get("/v1/incidents")
    assert missing_token.status_code == 401
    assert missing_token.json() == {
        "error": {"code": "unauthorized", "message": "Bearer token required"}
    }
    unknown_route = client.post("/v1/incidents/x/reopen", headers=auth(), json={"version": 1})
    assert unknown_route.status_code == 404
    assert unknown_route.json()["error"]["code"] == "not_found"
    bad_filter = client.get("/v1/incidents?limit=0", headers=auth())
    assert bad_filter.status_code == 422
    assert bad_filter.json()["error"]["code"] == "validation_error"
    assert bad_filter.json()["error"]["details"][0]["location"] == ["query", "limit"]
