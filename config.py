# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""Application configuration and PostgreSQL connection settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
SQL_SCRIPT_PATH = PROJECT_ROOT / "sql" / "create_dw.sql"
REJECTED_DIR = PROJECT_ROOT / "rejected"
SAMPLE_CSV_PATH = PROJECT_ROOT / "data" / "sample_deliveries.csv"


def resolve_default_csv_path(root: Path | None = None) -> Path:
    """Resolve the active default CSV: local Projet3.csv first, then public synthetic sample."""
    base = root or PROJECT_ROOT
    for candidate in (
        base / "Projet3.csv",
        base / "data" / "Projet3.csv",
        base / "data" / "sample_deliveries.csv",
    ):
        if candidate.exists():
            return candidate
    return base / "data" / "sample_deliveries.csv"


DEFAULT_CSV_PATH = resolve_default_csv_path()
ENV_PATH = PROJECT_ROOT / ".env"

ALLOWED_DATA_EXTENSIONS = (".csv",)


@dataclass(frozen=True)
class DBConfig:
    """PostgreSQL connection parameters without exposing password in repr."""

    host: str = "localhost"
    port: int = 5432
    database: str = "bi_projet3_dw"
    user: str = "postgres"
    password: str = field(default="", repr=False)
    admin_database: str = "postgres"

    def to_psycopg2_kwargs(self, database_override: str | None = None) -> dict[str, object]:
        """Return keyword arguments suitable for psycopg2.connect."""
        return {
            "host": self.host,
            "port": int(self.port),
            "dbname": database_override or self.database,
            "user": self.user,
            "password": self.password,
        }


def load_db_config(env_file: Path | None = None) -> DBConfig:
    """Load database settings from .env and environment variables."""
    target_env = env_file or ENV_PATH
    if target_env.exists():
        load_dotenv(target_env, override=True)

    port_raw = os.getenv("PGPORT", "5432").strip() or "5432"
    return DBConfig(
        host=os.getenv("PGHOST", "localhost").strip() or "localhost",
        port=int(port_raw),
        database=os.getenv("PGDATABASE", "bi_projet3_dw").strip() or "bi_projet3_dw",
        user=os.getenv("PGUSER", "postgres").strip() or "postgres",
        password=os.getenv("PGPASSWORD", ""),
        admin_database=os.getenv("PG_ADMIN_DATABASE", "postgres").strip() or "postgres",
    )


def list_workspace_csv_files(root: Path | None = None) -> list[Path]:
    """Return CSV files scoped safely to the workspace root (and optional data/ folder)."""
    base = (root or PROJECT_ROOT).resolve()
    candidates: list[Path] = []
    for folder in (base, base / "data"):
        if folder.is_dir():
            for entry in sorted(folder.iterdir()):
                if entry.is_file() and entry.suffix.lower() in ALLOWED_DATA_EXTENSIONS:
                    candidates.append(entry)
    return candidates
