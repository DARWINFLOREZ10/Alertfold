import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_DB_PATH = "data/alertfold.db"


@dataclass(frozen=True)
class Settings:
    db_path: str = DEFAULT_DB_PATH

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        return cls(db_path=environ.get("ALERTFOLD_DB") or DEFAULT_DB_PATH)
