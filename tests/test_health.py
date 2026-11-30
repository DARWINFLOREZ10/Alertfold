import sqlite3

from fastapi.testclient import TestClient

from alertfold.app import create_app
from alertfold.config import Settings
from alertfold.db import SCHEMA_VERSION


def test_live_and_ready(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "health.db")))) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/health/ready").json() == {"status": "ready"}


def test_ready_fails_when_schema_is_behind(tmp_path):
    path = tmp_path / "behind.db"
    app = create_app(Settings(db_path=str(path)))
    with sqlite3.connect(path) as conn:
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION - 1}")
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "not_ready"


def test_migrations_upgrade_an_unversioned_database_once(tmp_path):
    path = tmp_path / "legacy.db"
    create_app(Settings(db_path=str(path)))
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version=0")
    app = create_app(Settings(db_path=str(path)))
    assert app.state.db.is_ready()


def test_root_points_to_the_docs(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "root.db")))) as client:
        response = client.get("/", follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/docs"


def test_docs_offer_bearer_authorization(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "docs.db")))) as client:
        schema = client.get("/openapi.json").json()
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    assert {"HTTPBearer": []} in schema["paths"]["/v1/incidents"]["get"]["security"]
