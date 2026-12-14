"""End-to-end pipeline and Streamlit app integrity tests."""

from __future__ import annotations

import ast
from pathlib import Path
import pytest

from config import PROJECT_ROOT, load_db_config
from tests.conftest import PROJET3_CSV_PATH, requires_projet3
from dashboard import (
    build_distribution_histogram,
    build_ranking_bar_chart,
    build_trend_line_chart,
    compute_kpis,
    load_analysis_data,
)
from db import init_dw_schema, test_connection as check_db_connection
from etl import run_etl
from ml import run_chronological_forecast


def test_app_syntax_and_no_deprecated_streamlit_args() -> None:
    app_path = PROJECT_ROOT / "app.py"
    source = app_path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(app_path))
    assert "use_container_width" not in source


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_full_bi_pipeline_end_to_end() -> None:
    from olap import create_olap_manager

    assert PROJET3_CSV_PATH is not None
    cfg = load_db_config()
    ok_conn, msg_conn = check_db_connection(cfg, use_admin_db=True)
    assert ok_conn, msg_conn

    ok_schema, msg_schema = init_dw_schema(cfg)
    assert ok_schema, msg_schema

    etl_res = run_etl(cfg, [PROJET3_CSV_PATH])
    assert etl_res.success, etl_res.message
    assert etl_res.loaded_rows == 4999
    assert etl_res.orphan_fk_count == 0

    df = load_analysis_data(cfg)
    assert len(df) == 4999
    kpis = compute_kpis(df)
    assert kpis["nb_livraisons"] == 4999

    assert len(build_trend_line_chart(df).data) == 1
    assert len(build_distribution_histogram(df).data) == 1
    assert len(build_ranking_bar_chart(df).data) == 1

    with create_olap_manager(cfg) as mgr:
        ru = mgr.rollup("Temps_Annee")
        assert len(ru) == 30
        assert int(ru["Nb_Livraisons"].sum()) == 4999
        dc = mgr.dice_cube(years=[2006, 2007], origin_countries=["Pays 1", "Pays 99"])
        assert not dc.empty

    ml_res = run_chronological_forecast(df, target="prix_commande", horizon_years=3)
    assert len(ml_res.metrics_table) == 3
    assert len(ml_res.future_forecast) == 3
