"""Tests for optional chronological ML forecasting module."""

from __future__ import annotations

import pytest

from config import load_db_config
from dashboard import load_analysis_data
from ml import build_forecast_chart, run_chronological_forecast
from tests.conftest import requires_projet3


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_ml_chronological_split_and_metrics(ensure_projet3_dw: None) -> None:
    cfg = load_db_config()
    df = load_analysis_data(cfg)

    result = run_chronological_forecast(df, target="prix_commande", horizon_years=3)
    assert max(result.train_years) < min(result.test_years)
    assert len(result.metrics_table) == 3
    assert set(result.metrics_table["Modèle"].tolist()) == {
        "Naïf (Persistance t-1)",
        "Ridge (Régression linéaire régularisée)",
        "Random Forest (Arbres régularisés)",
    }
    assert (result.metrics_table["MAE"] >= 0).all()
    assert (result.metrics_table["RMSE"] >= 0).all()
    assert len(result.future_forecast) == 3
    assert result.future_forecast["annee"].tolist() == [2008, 2009, 2010]

    fig = build_forecast_chart(result)
    assert len(fig.data) == 5
