import argparse
import os
import secrets
import signal
import threading
from types import FrameType

import uvicorn

from .bootstrap import insert_tenant
from .config import Settings
from .db import Database
from .log import configure_logging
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
    token = secrets.token_urlsafe(32)
    webhook_secret = secrets.token_urlsafe(32)
    with Database(settings.db_path).transaction() as conn:
        tenant_id = insert_tenant(conn, name, token, webhook_secret)
    print(f"TENANT_ID={tenant_id}\nADMIN_TOKEN={token}\nWEBHOOK_SECRET={webhook_secret}")
    print("Save these values securely; the admin token cannot be recovered.")


if __name__ == "__main__":
    main()
