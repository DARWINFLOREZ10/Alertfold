import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_DB_PATH = "data/alertfold.db"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class Settings:
    db_path: str = DEFAULT_DB_PATH
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        log_level = environ.get("ALERTFOLD_LOG_LEVEL", "INFO").upper()
        if log_level not in LOG_LEVELS:
            raise ValueError(f"ALERTFOLD_LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}")
        return cls(db_path=environ.get("ALERTFOLD_DB") or DEFAULT_DB_PATH, log_level=log_level)
