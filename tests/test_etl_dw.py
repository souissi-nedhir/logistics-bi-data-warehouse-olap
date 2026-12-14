"""Integration tests for PostgreSQL DW, pygrametl ETL, and security."""

from __future__ import annotations

from decimal import Decimal
import pandas as pd
import pytest

from config import DBConfig, REJECTED_DIR, load_db_config
from db import fetch_dataframe, fetch_etl_history, get_table_counts, test_connection as check_db_connection
from etl import run_etl
from tests.conftest import PROJET3_CSV_PATH, requires_projet3


def test_connection_failure_does_not_leak_password() -> None:
    secret = "SuperSecretTestPassword123!"
    bad_cfg = DBConfig(
        host="localhost",
        port=59999,
        database="nonexistent_db",
        user="postgres",
        password=secret,
    )
    ok, msg = check_db_connection(bad_cfg)
    assert not ok
    assert secret not in msg


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_etl_idempotency_and_integrity() -> None:
    assert PROJET3_CSV_PATH is not None
    cfg = load_db_config()

    res1 = run_etl(cfg, [PROJET3_CSV_PATH])
    assert res1.success, res1.message
    assert res1.validation.is_reconciled
    assert res1.validation.raw_rows == 5002
    assert res1.validation.accepted_rows == 4999
    assert res1.validation.rejected_rows == 3
    assert res1.loaded_rows == 4999
    assert res1.orphan_fk_count == 0

    res2 = run_etl(cfg, [PROJET3_CSV_PATH])
    assert res2.success, res2.message
    assert res2.loaded_rows == 4999
    assert res2.orphan_fk_count == 0

    counts = get_table_counts(cfg)
    assert counts["fact_livraison"] == 4999
    assert counts["dim_fournisseur"] == 165
    assert counts["dim_pays"] == 53
    assert counts["dim_temps"] == 3847
    assert counts["etl_run_log"] >= 2

    sums = fetch_dataframe(
        cfg,
        "SELECT COUNT(*) AS n, SUM(qte) AS sq, SUM(prix_commande) AS sp FROM dw.fact_livraison;",
    )
    assert int(sums.loc[0, "n"]) == 4999
    assert Decimal(str(sums.loc[0, "sq"])) == Decimal("251965159.60")
    assert Decimal(str(sums.loc[0, "sp"])) == Decimal("249427434.6743")

    rejected_csv = REJECTED_DIR / "rejected_records_latest.csv"
    assert rejected_csv.exists()
    rej_df = pd.read_csv(rejected_csv, sep=";")
    assert len(rej_df) == 3
    assert set(rej_df["line_number"].tolist()) == {8, 998, 3601}

    hist = fetch_etl_history(cfg, limit=5)
    assert not hist.empty
    assert hist.iloc[0]["status"] == "SUCCESS"
