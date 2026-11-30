import argparse
import os
import secrets
import signal
import threading
import uuid
from types import FrameType

import uvicorn

from .config import Settings
from .db import Database
from .log import configure_logging
from .security import hash_token
from .worker import run


def main() -> None:
    parser = argparse.ArgumentParser(prog="alertfold", description="Alertfold administration")
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser("bootstrap", help="create a tenant and print its credentials")
    bootstrap.add_argument("--tenant", default="demo")
    commands.add_parser("worker", help="dispatch the outbox in this process")
    serve = commands.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    serve.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    settings = Settings.from_env()
    configure_logging(settings.log_level)
    if args.command == "serve":
        serve_api(args.host, args.port, args.reload, settings.log_level)
    elif args.command == "worker":
        run_worker(settings)
    else:
        bootstrap_tenant(settings, args.tenant)


def serve_api(host: str, port: int, reload: bool, log_level: str) -> None:
    # log_config=None keeps uvicorn from replacing the JSON handler.
    uvicorn.run(
        "alertfold.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        log_config=None,
        log_level=log_level.lower(),
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


def run_worker(settings: Settings) -> None:
    stop = threading.Event()

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    run(Database(settings.db_path), stop, interval=settings.worker_interval)


def bootstrap_tenant(settings: Settings, name: str) -> None:
    db = Database(settings.db_path)
    tenant_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(32)
    webhook_secret = secrets.token_urlsafe(32)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO tenants (id, name, webhook_secret) VALUES (?, ?, ?)",
            (tenant_id, name, webhook_secret),
        )
        conn.execute(
            "INSERT INTO api_keys (token_hash, tenant_id, role) VALUES (?, ?, 'admin')",
            (hash_token(token), tenant_id),
        )
    print(f"TENANT_ID={tenant_id}\nADMIN_TOKEN={token}\nWEBHOOK_SECRET={webhook_secret}")
    print("Save these values securely; the admin token cannot be recovered.")


if __name__ == "__main__":
    main()
