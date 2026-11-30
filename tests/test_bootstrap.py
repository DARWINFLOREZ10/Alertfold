import logging

import pytest
from fastapi.testclient import TestClient

from alertfold.app import create_app
from alertfold.config import BootstrapSettings, Settings

TOKEN = "admin-token-" + "a" * 32
SECRET = "webhook-secret-" + "b" * 32


def settings(tmp_path, token=TOKEN, secret=SECRET):
    return Settings(
        db_path=str(tmp_path / "bootstrap.db"),
        bootstrap=BootstrapSettings(tenant="acme", admin_token=token, webhook_secret=secret),
    )


def counts(app):
    with app.state.db.connect() as conn:
        tenants = conn.execute("SELECT count(*) FROM tenants").fetchone()[0]
        keys = conn.execute("SELECT count(*) FROM api_keys").fetchone()[0]
    return tenants, keys


def test_bootstrap_runs_once_and_never_logs_secrets(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    for _ in range(3):
        app = create_app(settings(tmp_path))
        with TestClient(app) as client:
            response = client.get("/v1/services", headers={"Authorization": f"Bearer {TOKEN}"})
            assert response.status_code == 200
    assert counts(app) == (1, 1)
    with app.state.db.connect() as conn:
        stored = conn.execute("SELECT token_hash FROM api_keys").fetchone()[0]
    assert stored != TOKEN
    assert "bootstrap_tenant_created" in caplog.text
    assert "bootstrap_already_applied" in caplog.text
    assert TOKEN not in caplog.text
    assert SECRET not in caplog.text
    assert TOKEN not in repr(settings(tmp_path))


def test_bootstrap_keeps_existing_secret_and_adds_a_new_token(tmp_path, caplog):
    with TestClient(create_app(settings(tmp_path))):
        pass
    other_token = "rotated-token-" + "c" * 32
    other_secret = "other-secret-" + "d" * 32
    app = create_app(settings(tmp_path, token=other_token, secret=other_secret))
    with TestClient(app):
        pass
    assert counts(app) == (1, 2)
    with app.state.db.connect() as conn:
        assert conn.execute("SELECT webhook_secret FROM tenants").fetchone()[0] == SECRET
    assert "bootstrap_webhook_secret_differs" in caplog.text
    assert other_secret not in caplog.text
    assert other_token not in caplog.text


def test_bootstrap_variables_are_all_or_nothing():
    assert Settings.from_env({}).bootstrap is None
    with pytest.raises(ValueError, match="ALERTFOLD_BOOTSTRAP_WEBHOOK_SECRET"):
        Settings.from_env(
            {"ALERTFOLD_BOOTSTRAP_TENANT": "acme", "ALERTFOLD_BOOTSTRAP_ADMIN_TOKEN": TOKEN}
        )
    with pytest.raises(ValueError, match="at least 32"):
        Settings.from_env(
            {
                "ALERTFOLD_BOOTSTRAP_TENANT": "acme",
                "ALERTFOLD_BOOTSTRAP_ADMIN_TOKEN": "short",
                "ALERTFOLD_BOOTSTRAP_WEBHOOK_SECRET": SECRET,
            }
        )
    loaded = Settings.from_env(
        {
            "ALERTFOLD_BOOTSTRAP_TENANT": "acme",
            "ALERTFOLD_BOOTSTRAP_ADMIN_TOKEN": TOKEN,
            "ALERTFOLD_BOOTSTRAP_WEBHOOK_SECRET": SECRET,
        }
    )
    assert loaded.bootstrap == BootstrapSettings("acme", TOKEN, SECRET)
