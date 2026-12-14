"""Shared pytest fixtures and conditional markers for academic Projet3.csv tests."""

from __future__ import annotations

from pathlib import Path
import pytest

from config import PROJECT_ROOT, load_db_config
from db import get_table_counts, init_dw_schema
from etl import run_etl


def find_projet3_csv() -> Path | None:
    """Return the local Projet3.csv path if present, else None."""
    for candidate in (PROJECT_ROOT / "Projet3.csv", PROJECT_ROOT / "data" / "Projet3.csv"):
        if candidate.exists():
            return candidate
    return None


PROJET3_CSV_PATH = find_projet3_csv()

requires_projet3 = pytest.mark.skipif(
    PROJET3_CSV_PATH is None,
    reason="Academic Projet3.csv is excluded from Git; run locally with Projet3.csv to verify exact course benchmarks.",
)


@pytest.fixture(scope="session")
def ensure_projet3_dw() -> None:
    """Ensure bi_projet3_dw is initialized and populated with Projet3.csv before read tests."""
    if PROJET3_CSV_PATH is None:
        return
    cfg = load_db_config()
    try:
        counts = get_table_counts(cfg)
        if counts.get("fact_livraison") == 4999 and counts.get("dim_fournisseur") == 165:
            return
    except Exception:
        pass
    ok_schema, msg_schema = init_dw_schema(cfg)
    assert ok_schema, msg_schema
    res = run_etl(cfg, [PROJET3_CSV_PATH])
    assert res.success, res.message
