import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from alertfold.app import create_app
from alertfold.config import Settings


def seed(db):
    with db.transaction() as conn:
        conn.execute("INSERT INTO tenants VALUES (?,?,?)", ("t1", "One", "secret-one"))
        conn.execute("INSERT INTO services VALUES (?,?,?)", ("s1", "t1", "Payments"))


def send_event(client):
    raw = json.dumps(
        {"external_id": "e1", "fingerprint": "f1", "title": "Disk full", "severity": "low"}
    ).encode()
    signature = "sha256=" + hmac.new(b"secret-one", raw, hashlib.sha256).hexdigest()
    response = client.post(
        "/v1/services/s1/events", content=raw, headers={"X-Alertfold-Signature": signature}
    )
    assert response.status_code == 202


def outbox_statuses(db):
    with db.connect() as conn:
        return [row[0] for row in conn.execute("SELECT status FROM outbox")]


def test_embedded_worker_delivers_and_stops_with_the_app(tmp_path):
    settings = Settings(
        db_path=str(tmp_path / "embedded.db"), embedded_worker=True, worker_interval=0.05
    )
    app = create_app(settings)
    seed(app.state.db)
    with TestClient(app) as client:
        worker = app.state.worker
        assert worker is not None and not worker.done()
        send_event(client)
        deadline = time.monotonic() + 5
        while outbox_statuses(app.state.db) != ["delivered"] and time.monotonic() < deadline:
            time.sleep(0.02)
        assert outbox_statuses(app.state.db) == ["delivered"]
    assert worker.done()
    assert worker.exception() is None


def test_worker_stays_off_unless_enabled(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "plain.db"), worker_interval=0.05))
    seed(app.state.db)
    with TestClient(app) as client:
        assert app.state.worker is None
        send_event(client)
        time.sleep(0.2)
    assert outbox_statuses(app.state.db) == ["pending"]


def test_embedded_worker_flag_is_read_from_the_environment():
    assert Settings.from_env({"ALERTFOLD_EMBEDDED_WORKER": "true"}).embedded_worker
    assert not Settings.from_env({}).embedded_worker


def test_settings_reject_ambiguous_values():
    with pytest.raises(ValueError, match="ALERTFOLD_EMBEDDED_WORKER"):
        Settings.from_env({"ALERTFOLD_EMBEDDED_WORKER": "maybe"})
    with pytest.raises(ValueError, match="ALERTFOLD_WORKER_INTERVAL"):
        Settings.from_env({"ALERTFOLD_WORKER_INTERVAL": "0"})
