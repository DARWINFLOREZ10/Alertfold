import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_DB_PATH = "data/alertfold.db"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off", ""})


@dataclass(frozen=True)
class Settings:
    db_path: str = DEFAULT_DB_PATH
    log_level: str = "INFO"
    embedded_worker: bool = False
    worker_interval: float = 1.0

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
        )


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
