"""Offline unit tests and full E2E integration tests using the public synthetic sample dataset."""

from __future__ import annotations

from pathlib import Path
from dataclasses import replace
import pandas as pd
import psycopg2
import pytest

from config import PROJECT_ROOT, SAMPLE_CSV_PATH, load_db_config, resolve_default_csv_path
from dashboard import (
    build_distribution_histogram,
    build_ranking_bar_chart,
    build_trend_line_chart,
    compute_kpis,
    filter_analysis_data,
    get_filter_options,
    load_analysis_data,
)
from db import fetch_dataframe, get_table_counts, init_dw_schema, test_connection as check_db_connection
from etl import extract_and_validate_csv, preview_csv, run_etl
from ml import build_forecast_chart, run_chronological_forecast
from scripts.generate_sample_data import MISSING_YEARS, generate_sample_csv


def _validation_records_to_analysis_df(csv_path: Path, tmp_dir: Path) -> pd.DataFrame:
    """Build an in-memory DataFrame matching dw.v_livraisons_analyse columns for offline tests."""
    val = extract_and_validate_csv([csv_path], rejected_dir=tmp_dir / "rej")
    rows = []
    for idx, rec in enumerate(val.accepted_records, start=1):
        dt = rec.date_livraison
        trimestre = (dt.month - 1) // 3 + 1
        rows.append(
            {
                "livraison_sk": idx,
                "source_id": rec.source_id,
                "temps_sk": int(dt.strftime("%Y%m%d")),
                "date_complete": pd.Timestamp(dt.date()),
                "annee": dt.year,
                "trimestre": trimestre,
                "trimestre_libelle": f"T{trimestre}",
                "mois": dt.month,
                "jour": dt.day,
                "heure_jour": dt.hour,
                "nom_fournisseur": rec.nom_fournisseur,
                "code_pays_origine": rec.code_pays_origine,
                "pays_origine_libelle": f"Pays {rec.code_pays_origine}",
                "code_pays_livraison": rec.code_pays_livraison,
                "pays_livraison_libelle": f"Pays {rec.code_pays_livraison}",
                "temps_livraison_sec": float(rec.temps_livraison_sec),
                "flag_duree_anomalie": rec.flag_duree_anomalie,
                "qte": float(rec.qte),
                "prix_commande": float(rec.prix_commande),
            }
        )
    return pd.DataFrame(rows)


def test_config_csv_fallback_resolution(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    sample = data_dir / "sample_deliveries.csv"
    sample.write_text("id\n", encoding="utf-8")

    # Falls back to sample_deliveries.csv when Projet3.csv is absent
    assert resolve_default_csv_path(tmp_path) == sample

    # Prefers data/Projet3.csv when present, and root Projet3.csv above all
    data_p3 = data_dir / "Projet3.csv"
    data_p3.write_text("id\n", encoding="utf-8")
    assert resolve_default_csv_path(tmp_path) == data_p3

    root_p3 = tmp_path / "Projet3.csv"
    root_p3.write_text("id\n", encoding="utf-8")
    assert resolve_default_csv_path(tmp_path) == root_p3


def test_sample_csv_reconciliation_and_determinism(tmp_path: Path) -> None:
    assert SAMPLE_CSV_PATH.exists(), "data/sample_deliveries.csv must be present"
    regen_path = tmp_path / "sample_regen.csv"
    generate_sample_csv(regen_path, n_valid=600, seed=42)
    assert regen_path.read_text(encoding="utf-8") == SAMPLE_CSV_PATH.read_text(encoding="utf-8")

    preview = preview_csv(SAMPLE_CSV_PATH, max_rows=10)
    assert preview["column_count"] == 9
    assert preview["raw_row_count"] == 603

    res = extract_and_validate_csv([SAMPLE_CSV_PATH], rejected_dir=tmp_path / "rej")
    assert res.is_reconciled
    assert res.raw_rows == 603
    assert res.parsed_rows == 603
    assert res.malformed_rows == 0
    assert res.accepted_rows == 600
    assert res.rejected_rows == 3
    assert res.anomaly_duration_rows == 1

    reasons = {r.reason for r in res.rejected_records}
    assert "EXACT_DUPLICATE_ROW" in reasons
    assert "EMPTY_ROW" in reasons
    assert any(r.startswith("INVALID_DELIVERY_DURATION_FORMAT:") for r in reasons)


def test_dashboard_logic_in_memory(tmp_path: Path) -> None:
    df = _validation_records_to_analysis_df(SAMPLE_CSV_PATH, tmp_path)
    opts = get_filter_options(df)
    assert len(opts["years"]) == 30
    assert len(opts["suppliers"]) == 25

    kpis = compute_kpis(df)
    assert kpis["nb_livraisons"] == 600
    assert kpis["nb_fournisseurs"] == 25

    sub = filter_analysis_data(df, years=[2006, 2007])
    assert 0 < len(sub) < 600

    fig = build_trend_line_chart(df, metric="prix_commande", granularity="Année")
    trace = fig.data[0]
    assert trace.connectgaps is False
    year_to_val = dict(zip(trace.x, trace.y))
    for missing_year in MISSING_YEARS:
        assert year_to_val[missing_year] is None

    assert len(build_distribution_histogram(df).data) == 1
    assert len(build_ranking_bar_chart(df, top_n=10).data) == 1


def test_ml_chronological_in_memory(tmp_path: Path) -> None:
    df = _validation_records_to_analysis_df(SAMPLE_CSV_PATH, tmp_path)
    result = run_chronological_forecast(df, target="prix_commande", horizon_years=3)
    assert max(result.train_years) < min(result.test_years)
    assert len(result.metrics_table) == 3
    assert result.future_forecast["annee"].tolist() == [2008, 2009, 2010]
    assert any("30 années observées" in note for note in result.notes)
    assert len(build_forecast_chart(result).data) == 5


@pytest.mark.integration
def test_sample_full_bi_pipeline_end_to_end(tmp_path: Path) -> None:
    from olap import create_olap_manager

    base_cfg = load_db_config()
    sample_db = "bi_projet3_sample_test"
    cfg = replace(base_cfg, database=sample_db)

    # Ensure an isolated test database so bi_projet3_dw is never polluted
    admin_conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(database_override=cfg.admin_database), connect_timeout=5)
    admin_conn.autocommit = True
    try:
        with admin_conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {sample_db};")
    finally:
        admin_conn.close()

    try:
        ok_conn, msg_conn = check_db_connection(cfg, use_admin_db=True)
        assert ok_conn, msg_conn

        ok_schema, msg_schema = init_dw_schema(cfg)
        assert ok_schema, msg_schema

        res1 = run_etl(cfg, [SAMPLE_CSV_PATH], rejected_dir=tmp_path / "rej1")
        assert res1.success, res1.message
        assert res1.loaded_rows == 600
        assert res1.orphan_fk_count == 0

        # Idempotent re-run must keep exact counts
        res2 = run_etl(cfg, [SAMPLE_CSV_PATH], rejected_dir=tmp_path / "rej2")
        assert res2.success, res2.message
        assert res2.loaded_rows == 600
        assert res2.orphan_fk_count == 0

        counts = get_table_counts(cfg)
        assert counts["fact_livraison"] == 600
        assert counts["dim_fournisseur"] == 25
        assert counts["dim_pays"] == 23

        # Verify curated analytical SQL queries run cleanly
        queries_sql = (PROJECT_ROOT / "sql" / "analytical_queries.sql").read_text(encoding="utf-8")
        statements = [
            s.strip()
            for s in queries_sql.split(";")
            if s.strip() and not all(line.startswith("--") or not line.strip() for line in s.strip().splitlines())
        ]
        assert len(statements) == 9
        for stmt in statements:
            q_df = fetch_dataframe(cfg, stmt + ";")
            assert isinstance(q_df, pd.DataFrame)

        df = load_analysis_data(cfg)
        assert len(df) == 600

        with create_olap_manager(cfg) as mgr:
            ru = mgr.rollup("Temps_Annee")
            assert len(ru) == 30
            assert int(ru["Nb_Livraisons"].sum()) == 600

            sql_years = fetch_dataframe(
                cfg,
                """
                SELECT annee,
                       COUNT(*) AS nb_livraisons,
                       SUM(prix_commande)::double precision AS prix_total
                FROM dw.v_livraisons_analyse
                GROUP BY annee
                ORDER BY annee;
                """,
            )
            merged = ru.merge(sql_years, on="annee")
            assert (merged["Nb_Livraisons"] == merged["nb_livraisons"]).all()
            assert (merged["Prix_Total"] - merged["prix_total"]).abs().max() < 1e-2

            dc = mgr.dice_cube(years=[2006, 2007], levels=["annee", "pays_origine_libelle"])
            assert not dc.empty
            piv = mgr.pivot_cube(index_col="annee", columns_col="pays_origine_libelle", years=[2006, 2007])
            assert not piv.empty

        ml_res = run_chronological_forecast(df, target="qte", horizon_years=2)
        assert len(ml_res.future_forecast) == 2
    finally:
        cleanup_conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(database_override=cfg.admin_database), connect_timeout=5)
        cleanup_conn.autocommit = True
        try:
            with cleanup_conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid();",
                    (sample_db,),
                )
                cur.execute(f"DROP DATABASE IF EXISTS {sample_db};")
        finally:
            cleanup_conn.close()
