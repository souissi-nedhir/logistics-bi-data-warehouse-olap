"""Tests for dashboard data loading, filtering, KPIs, and Plotly figures."""

from __future__ import annotations

import pytest

from config import load_db_config
from tests.conftest import requires_projet3
from dashboard import (
    build_distribution_histogram,
    build_ranking_bar_chart,
    build_trend_line_chart,
    compute_kpis,
    filter_analysis_data,
    get_filter_options,
    load_analysis_data,
)


MISSING_YEARS = {1973, 1976, 1979, 1981, 1984, 1988, 1991, 1995}


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_dashboard_load_filter_and_kpis(ensure_projet3_dw: None) -> None:
    cfg = load_db_config()
    df = load_analysis_data(cfg)
    assert len(df) == 4999

    options = get_filter_options(df)
    assert len(options["years"]) == 30
    assert len(options["suppliers"]) == 165
    assert len(options["origin_countries"]) == 53
    assert len(options["dest_countries"]) == 51

    kpis_all = compute_kpis(df)
    assert kpis_all["nb_livraisons"] == 4999
    assert kpis_all["nb_fournisseurs"] == 165
    assert abs(kpis_all["qte_totale"] - 251965159.60) < 0.01
    assert abs(kpis_all["prix_total"] - 249427434.6743) < 0.01

    sub = filter_analysis_data(df, years=[2006, 2007])
    assert 0 < len(sub) < len(df)
    kpis_sub = compute_kpis(sub)
    assert kpis_sub["nb_livraisons"] == len(sub)

    empty_sub = filter_analysis_data(df, years=[1900])
    assert empty_sub.empty
    assert compute_kpis(empty_sub)["nb_livraisons"] == 0


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_dashboard_charts_and_missing_year_gaps(ensure_projet3_dw: None) -> None:
    cfg = load_db_config()
    df = load_analysis_data(cfg)

    line_fig = build_trend_line_chart(df, metric="prix_commande", granularity="Année")
    assert len(line_fig.data) == 1
    trace = line_fig.data[0]
    assert trace.connectgaps is False
    x_years = list(trace.x)
    y_vals = list(trace.y)
    assert x_years[0] == 1970 and x_years[-1] == 2007
    assert len(x_years) == 38
    year_to_val = dict(zip(x_years, y_vals))
    for missing_y in MISSING_YEARS:
        assert year_to_val[missing_y] is None

    hist_fig = build_distribution_histogram(df, column="temps_livraison_sec", nbins=30)
    assert len(hist_fig.data) == 1
    assert hist_fig.data[0].type == "histogram"

    bar_fig = build_ranking_bar_chart(df, dimension="nom_fournisseur", metric="qte", top_n=10)
    assert len(bar_fig.data) == 1
    assert bar_fig.data[0].type == "bar"
    assert len(bar_fig.data[0].x) == 10
