import argparse
import logging
import secrets
import uuid

from .config import Settings
from .db import Database
from .security import hash_token
from .worker import run


def main() -> None:
    parser = argparse.ArgumentParser(prog="alertfold", description="Alertfold administration")
    parser.add_argument("command", choices=["bootstrap", "worker"])
    parser.add_argument("--tenant", default="demo")
    args = parser.parse_args()
    settings = Settings.from_env()
    db = Database(settings.db_path)
    if args.command == "worker":
        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
        )
        run(db)
    else:
        tenant_id = str(uuid.uuid4())
        token = secrets.token_urlsafe(32)
        webhook_secret = secrets.token_urlsafe(32)
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO tenants (id, name, webhook_secret) VALUES (?, ?, ?)",
                (tenant_id, args.tenant, webhook_secret),
            )
            conn.execute(
                "INSERT INTO api_keys (token_hash, tenant_id, role) VALUES (?, ?, 'admin')",
                (hash_token(token), tenant_id),
            )
        print(f"TENANT_ID={tenant_id}\nADMIN_TOKEN={token}\nWEBHOOK_SECRET={webhook_secret}")
        print("Save these values securely; the admin token cannot be recovered.")


if __name__ == "__main__":
    main()
