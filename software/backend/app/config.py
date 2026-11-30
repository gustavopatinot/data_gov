"""Environment-driven configuration for the SECOP Intelligence FastAPI backend."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000,"
    "http://localhost:5173,"
    "http://127.0.0.1:3000,"
    "http://127.0.0.1:5173"
)


def _parse_origins(raw: str) -> list[str]:
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://localhost:3000", "http://localhost:5173"]


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings loaded from environment variables."""

    db_path: Path = field(default_factory=lambda: Path("data/secop.duckdb"))
    data_dir: Path = field(default_factory=lambda: Path("data"))
    cors_origins: list[str] = field(default_factory=lambda: _parse_origins(DEFAULT_CORS_ORIGINS))
    api_title: str = "SECOP Intelligence API"
    api_version: str = "1.0.0"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> Settings:
        """Load settings from standard SECOP_* environment variables."""
        db_path = Path(os.getenv("SECOP_DB_PATH", "data/secop.duckdb"))
        data_dir = Path(os.getenv("SECOP_DATA_DIR", "data"))
        cors_raw = os.getenv("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
        api_title = os.getenv("API_TITLE", "SECOP Intelligence API")
        api_version = os.getenv("API_VERSION", "1.0.0")
        log_level = os.getenv("LOG_LEVEL", "INFO")
        return cls(
            db_path=db_path,
            data_dir=data_dir,
            cors_origins=_parse_origins(cors_raw),
            api_title=api_title,
            api_version=api_version,
            log_level=log_level,
        )
