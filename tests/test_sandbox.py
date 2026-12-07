import logging

from fastapi.testclient import TestClient

from alertfold.app import create_app
from alertfold.config import Settings


def make_client(tmp_path, **overrides):
    settings = Settings(db_path=str(tmp_path / "sandbox.db"), sandbox=True, **overrides)
    return TestClient(create_app(settings))


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_sandbox_runs_the_whole_flow_without_the_owner_token(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    with make_client(tmp_path) as client:
        created = client.post("/v1/sandbox")
        assert created.status_code == 201
        sandbox = created.json()
        sample = sandbox["sample_event"]
        event = client.post(
            f"/v1/services/{sandbox['service_id']}/events",
            content=sample["body"],
            headers={"X-Alertfold-Signature": sample["signature"]},
        )
        assert event.status_code == 202
        incident_id = event.json()["incident_id"]
        headers = bearer(sandbox["admin_token"])
        ack = client.post(
            f"/v1/incidents/{incident_id}/acknowledge", headers=headers, json={"version": 1}
        )
        assert ack.json()["status"] == "acknowledged"
        done = client.post(
            f"/v1/incidents/{incident_id}/resolve", headers=headers, json={"version": 2}
        )
        assert done.json()["status"] == "resolved"
    assert "sandbox_created" in caplog.text
    assert sandbox["admin_token"] not in caplog.text
    assert sandbox["webhook_secret"] not in caplog.text


def test_sandboxes_cannot_see_each_other(tmp_path):
    with make_client(tmp_path) as client:
        first = client.post("/v1/sandbox").json()
        second = client.post("/v1/sandbox").json()
        sample = first["sample_event"]
        client.post(
            f"/v1/services/{first['service_id']}/events",
            content=sample["body"],
            headers={"X-Alertfold-Signature": sample["signature"]},
        )
        assert len(client.get("/v1/incidents", headers=bearer(first["admin_token"])).json()) == 1
        assert client.get("/v1/incidents", headers=bearer(second["admin_token"])).json() == []
        forged = client.post(
            f"/v1/services/{first['service_id']}/events",
            content=second["sample_event"]["body"],
            headers={"X-Alertfold-Signature": second["sample_event"]["signature"]},
        )
        assert forged.status_code == 401


def test_sandbox_stops_at_its_limit(tmp_path):
    with make_client(tmp_path, sandbox_limit=2) as client:
        assert client.post("/v1/sandbox").status_code == 201
        assert client.post("/v1/sandbox").status_code == 201
        full = client.post("/v1/sandbox")
        assert full.status_code == 429
        assert full.json()["error"]["code"] == "sandbox_full"


def test_sandbox_is_off_unless_enabled(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "off.db")))) as client:
        assert client.post("/v1/sandbox").status_code == 404
        assert "/v1/sandbox" not in client.get("/openapi.json").json()["paths"]


def test_docs_describe_the_event_body(tmp_path):
    with make_client(tmp_path) as client:
        schema = client.get("/openapi.json").json()
    body = schema["paths"]["/v1/services/{service_id}/events"]["post"]["requestBody"]
    assert "severity" in body["content"]["application/json"]["schema"]["properties"]


def test_sandbox_settings_come_from_the_environment():
    settings = Settings.from_env({"ALERTFOLD_SANDBOX": "true", "ALERTFOLD_SANDBOX_LIMIT": "50"})
    assert settings.sandbox
    assert settings.sandbox_limit == 50
    assert not Settings.from_env({}).sandbox


def test_docs_show_the_real_error_shape_and_the_guide(tmp_path):
    with make_client(tmp_path) as client:
        schema = client.get("/openapi.json").json()
    validation = schema["components"]["schemas"]["HTTPValidationError"]
    assert set(validation["properties"]) == {"error"}
    assert "ValidationError" not in schema["components"]["schemas"]
    assert "Try it without an account" in schema["info"]["description"]
