# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""PostgreSQL database connection, initialization, and safe query helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import psycopg2
from psycopg2 import sql

from config import DBConfig, SQL_SCRIPT_PATH


def _sanitize_db_error(exc: Exception) -> str:
    """Return a concise, credential-free error message."""
    msg = str(exc).strip()
    return msg.splitlines()[0] if msg else exc.__class__.__name__


def test_connection(cfg: DBConfig, use_admin_db: bool = False) -> tuple[bool, str]:
    """Test PostgreSQL connectivity without exposing credentials."""
    target_db = cfg.admin_database if use_admin_db else cfg.database
    try:
        conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(database_override=target_db), connect_timeout=5)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT version();")
                version_row = cur.fetchone()
            version_text = version_row[0].split(",")[0] if version_row else "PostgreSQL"
            return True, f"Connexion réussie à « {target_db} » sur {cfg.host}:{cfg.port} ({version_text})."
        finally:
            conn.close()
    except psycopg2.OperationalError as exc:
        return False, f"Échec de connexion à PostgreSQL ({cfg.host}:{cfg.port}/{target_db}) : {_sanitize_db_error(exc)}"
    except Exception as exc:
        return False, f"Erreur inattendue lors du test de connexion : {_sanitize_db_error(exc)}"


def ensure_database_exists(cfg: DBConfig) -> tuple[bool, str]:
    """Create the project database if absent, without altering any existing database."""
    try:
        conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(database_override=cfg.admin_database), connect_timeout=5)
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (cfg.database,))
                exists = cur.fetchone() is not None
                if exists:
                    return True, f"La base de données « {cfg.database} » existe déjà."
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cfg.database)))
            return True, f"Base de données « {cfg.database} » créée avec succès."
        finally:
            conn.close()
    except Exception as exc:
        return False, f"Impossible de vérifier ou créer la base « {cfg.database} » : {_sanitize_db_error(exc)}"


def init_dw_schema(cfg: DBConfig, sql_path: Path | None = None) -> tuple[bool, str]:
    """Ensure the project database exists and execute the idempotent DW DDL script."""
    ok_db, msg_db = ensure_database_exists(cfg)
    if not ok_db:
        return False, msg_db

    ddl_path = sql_path or SQL_SCRIPT_PATH
    if not ddl_path.exists():
        return False, f"Script SQL introuvable : {ddl_path}"

    ddl_sql = ddl_path.read_text(encoding="utf-8")
    try:
        conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(), connect_timeout=5)
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(ddl_sql)
            return True, f"{msg_db} Schéma « dw » et vues initialisés avec succès."
        finally:
            conn.close()
    except Exception as exc:
        return False, f"Erreur lors de l'initialisation du schéma DW : {_sanitize_db_error(exc)}"


def fetch_dataframe(cfg: DBConfig, query: str, params: tuple[Any, ...] | None = None) -> pd.DataFrame:
    """Execute a read-only SQL query and return a DataFrame."""
    conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(), connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            columns = [desc[0] for desc in cur.description] if cur.description else []
            rows = cur.fetchall() if cur.description else []
        return pd.DataFrame(rows, columns=columns)
    finally:
        conn.close()


def get_table_counts(cfg: DBConfig) -> dict[str, int]:
    """Return row counts for core DW tables."""
    tables = ("dim_fournisseur", "dim_pays", "dim_temps", "fact_livraison", "etl_run_log")
    counts: dict[str, int] = {}
    conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(), connect_timeout=5)
    try:
        with conn.cursor() as cur:
            for tbl in tables:
                cur.execute(sql.SQL("SELECT COUNT(*) FROM dw.{};").format(sql.Identifier(tbl)))
                counts[tbl] = int(cur.fetchone()[0])
        return counts
    finally:
        conn.close()


def fetch_etl_history(cfg: DBConfig, limit: int = 20) -> pd.DataFrame:
    """Return recent ETL execution history from dw.etl_run_log."""
    query = """
        SELECT
            run_id,
            started_at,
            finished_at,
            duration_sec,
            source_files,
            raw_rows,
            parsed_rows,
            malformed_rows,
            accepted_rows,
            rejected_rows,
            loaded_rows,
            status,
            error_message
        FROM dw.etl_run_log
        ORDER BY run_id DESC
        LIMIT %s;
    """
    return fetch_dataframe(cfg, query, (int(limit),))
