import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_DB_PATH = "data/alertfold.db"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off", ""})
_BOOTSTRAP_VARS = (
    "ALERTFOLD_BOOTSTRAP_TENANT",
    "ALERTFOLD_BOOTSTRAP_ADMIN_TOKEN",
    "ALERTFOLD_BOOTSTRAP_WEBHOOK_SECRET",
)
MIN_SECRET_LENGTH = 32
DEFAULT_SANDBOX_LIMIT = 200


@dataclass(frozen=True)
class BootstrapSettings:
    tenant: str
    admin_token: str = field(repr=False)
    webhook_secret: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    db_path: str = DEFAULT_DB_PATH
    log_level: str = "INFO"
    embedded_worker: bool = False
    worker_interval: float = 1.0
    bootstrap: BootstrapSettings | None = None
    sandbox: bool = False
    sandbox_limit: int = DEFAULT_SANDBOX_LIMIT

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        log_level = environ.get("ALERTFOLD_LOG_LEVEL", "INFO").upper()
        if log_level not in LOG_LEVELS:
            raise ValueError(f"ALERTFOLD_LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}")
        return cls(
            db_path=environ.get("ALERTFOLD_DB") or DEFAULT_DB_PATH,
            log_level=log_level,
            embedded_worker=_flag(environ, "ALERTFOLD_EMBEDDED_WORKER"),
            worker_interval=_positive_float(environ, "ALERTFOLD_WORKER_INTERVAL", 1.0),
            bootstrap=_bootstrap(environ),
            sandbox=_flag(environ, "ALERTFOLD_SANDBOX"),
            sandbox_limit=_positive_int(environ, "ALERTFOLD_SANDBOX_LIMIT", DEFAULT_SANDBOX_LIMIT),
        )


def _bootstrap(environ: Mapping[str, str]) -> BootstrapSettings | None:
    values = [environ.get(name, "").strip() for name in _BOOTSTRAP_VARS]
    if not any(values):
        return None
    missing = [name for name, value in zip(_BOOTSTRAP_VARS, values, strict=True) if not value]
    if missing:
        raise ValueError(f"Set all bootstrap variables or none; missing {', '.join(missing)}")
    tenant, admin_token, webhook_secret = values
    for name, value in zip(_BOOTSTRAP_VARS[1:], (admin_token, webhook_secret), strict=True):
        if len(value) < MIN_SECRET_LENGTH:
            raise ValueError(f"{name} must be at least {MIN_SECRET_LENGTH} characters")
    return BootstrapSettings(tenant, admin_token, webhook_secret)


def _flag(environ: Mapping[str, str], name: str) -> bool:
    value = environ.get(name, "").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError(f"{name} must be true or false")


def _positive_float(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if value <= 0:
        raise ValueError(f"{name} must be a positive number of seconds")
    return value


def _positive_int(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name)
    if raw is None:
        return default
    if not raw.strip().isdigit() or int(raw) <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return int(raw)
