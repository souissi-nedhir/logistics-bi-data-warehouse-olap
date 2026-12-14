# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""Optional chronological forecasting module (ML bonus).

Important methodological notes:
- Uses strictly chronological train/test splits (never random shuffling).
- Uses only lagged historical features (no future leakage).
- Preserves missing-year awareness: only the 30 represented years exist in the
  series (8 years between 1970 and 2007 are absent from Projet3.csv).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

TARGET_LABELS: dict[str, str] = {
    "prix_commande": "PrixCommande annuel (unité source)",
    "qte": "Quantité annuelle (unité source)",
}


@dataclass
class MLForecastResult:
    """Container for chronological ML evaluation and future projections."""

    target: str
    annual_series: pd.DataFrame
    test_predictions: pd.DataFrame
    metrics_table: pd.DataFrame
    future_forecast: pd.DataFrame
    best_model_name: str
    train_years: list[int]
    test_years: list[int]
    notes: list[str]


def prepare_annual_features(df: pd.DataFrame, target: str = "prix_commande") -> pd.DataFrame:
    """Aggregate deliveries by observed year and build leak-free lag features."""
    if target not in TARGET_LABELS:
        raise ValueError(f"Cible ML non supportée : {target}")
    if df.empty:
        raise ValueError("Aucune donnée disponible pour la modélisation ML.")

    annual = (
        df.groupby("annee", as_index=False)
        .agg(
            qte=("qte", "sum"),
            prix_commande=("prix_commande", "sum"),
            nb_livraisons=("livraison_sk", "count"),
            temps_moyen_sec=("temps_livraison_sec", "mean"),
        )
        .sort_values("annee")
        .reset_index(drop=True)
    )
    annual["annee"] = annual["annee"].astype(int)
    annual["y"] = annual[target].astype(float)
    annual["lag_1"] = annual["y"].shift(1)
    annual["lag_2"] = annual["y"].shift(2)
    annual["rolling_mean_3"] = annual["y"].shift(1).rolling(window=3, min_periods=1).mean()
    annual["prev_nb_livraisons"] = annual["nb_livraisons"].shift(1).astype(float)
    annual["year_gap"] = annual["annee"].diff().fillna(1).astype(float)
    return annual


def _compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(math.sqrt(mean_squared_error(y_true, y_pred)))
    nonzero = y_true != 0
    if nonzero.any():
        mape = float(np.mean(np.abs((y_true[nonzero] - y_pred[nonzero]) / y_true[nonzero])) * 100.0)
    else:
        mape = 0.0
    return {"MAE": mae, "RMSE": rmse, "MAPE (%)": mape}


def run_chronological_forecast(
    df: pd.DataFrame,
    target: str = "prix_commande",
    test_ratio: float = 0.2,
    horizon_years: int = 3,
) -> MLForecastResult:
    """Train and evaluate naive baseline, Ridge, and RandomForest chronologically."""
    annual = prepare_annual_features(df, target=target)
    supervised = annual.dropna(subset=["lag_1", "lag_2", "prev_nb_livraisons"]).reset_index(drop=True)
    if len(supervised) < 8:
        raise ValueError("Série temporelle annuelle trop courte pour un découpage chronologique.")

    n_test = max(3, int(round(len(supervised) * test_ratio)))
    n_train = len(supervised) - n_test
    train_df = supervised.iloc[:n_train].copy()
    test_df = supervised.iloc[n_train:].copy()

    feature_cols = ["annee", "lag_1", "lag_2", "rolling_mean_3", "prev_nb_livraisons", "year_gap"]
    X_train = train_df[feature_cols].to_numpy(dtype=float)
    y_train = train_df["y"].to_numpy(dtype=float)
    X_test = test_df[feature_cols].to_numpy(dtype=float)
    y_test = test_df["y"].to_numpy(dtype=float)

    # 1. Naive persistence baseline: y_hat(t) = y(t-1)
    pred_naive = test_df["lag_1"].to_numpy(dtype=float)

    # 2. Ridge regression with feature standardization
    ridge_model = make_pipeline(StandardScaler(), Ridge(alpha=10.0))
    ridge_model.fit(X_train, y_train)
    pred_ridge = ridge_model.predict(X_test)

    # 3. RandomForestRegressor (shallow depth to limit overfitting on ~22 training years)
    rf_model = RandomForestRegressor(
        n_estimators=150,
        max_depth=4,
        min_samples_leaf=2,
        random_state=42,
    )
    rf_model.fit(X_train, y_train)
    pred_rf = rf_model.predict(X_test)

    metrics_rows = [
        {"Modèle": "Naïf (Persistance t-1)", **_compute_metrics(y_test, pred_naive)},
        {"Modèle": "Ridge (Régression linéaire régularisée)", **_compute_metrics(y_test, pred_ridge)},
        {"Modèle": "Random Forest (Arbres régularisés)", **_compute_metrics(y_test, pred_rf)},
    ]
    metrics_table = pd.DataFrame(metrics_rows).sort_values("RMSE").reset_index(drop=True)
    best_model_name = str(metrics_table.iloc[0]["Modèle"])

    test_predictions = pd.DataFrame(
        {
            "annee": test_df["annee"].astype(int).tolist(),
            "Reel": y_test,
            "Naïf": pred_naive,
            "Ridge": pred_ridge,
            "RandomForest": pred_rf,
        }
    )

    # Fit best ML models on all supervised years for iterative horizon projection
    X_full = supervised[feature_cols].to_numpy(dtype=float)
    y_full = supervised["y"].to_numpy(dtype=float)
    ridge_full = make_pipeline(StandardScaler(), Ridge(alpha=10.0)).fit(X_full, y_full)
    rf_full = RandomForestRegressor(
        n_estimators=150,
        max_depth=4,
        min_samples_leaf=2,
        random_state=42,
    ).fit(X_full, y_full)

    use_rf = best_model_name.startswith("Random Forest")
    active_model = rf_full if use_rf else ridge_full

    history_y = annual["y"].tolist()
    last_year = int(annual["annee"].iloc[-1])
    last_count = float(annual["nb_livraisons"].iloc[-1])
    future_rows = []
    for step in range(1, max(1, horizon_years) + 1):
        fut_year = last_year + step
        lag1 = history_y[-1]
        lag2 = history_y[-2]
        roll3 = float(np.mean(history_y[-3:]))
        x_next = np.array([[float(fut_year), lag1, lag2, roll3, last_count, 1.0]], dtype=float)
        if best_model_name.startswith("Naïf"):
            y_fut = float(lag1)
        else:
            y_fut = float(max(0.0, active_model.predict(x_next)[0]))
        history_y.append(y_fut)
        future_rows.append({"annee": fut_year, "Prevision": y_fut, "Modele": best_model_name})

    future_forecast = pd.DataFrame(future_rows)

    observed_years_count = len(annual)
    min_year = int(annual["annee"].iloc[0])
    max_year = int(annual["annee"].iloc[-1])
    missing_years_count = (max_year - min_year + 1) - observed_years_count

    notes = [
        "Validation strictement chronologique sans mélange aléatoire (aucune fuite du futur).",
        (
            f"Seules les {observed_years_count} années observées ({min_year}–{max_year}) "
            f"entrent dans l'entraînement ({missing_years_count} année(s) manquante(s) non interpolée(s))."
        ),
        (
            f"Avec {len(train_df)} observations annuelles d'entraînement, ces prévisions restent "
            "exploratoires et doivent être comparées au modèle naïf (persistance t-1)."
        ),
    ]

    return MLForecastResult(
        target=target,
        annual_series=annual,
        test_predictions=test_predictions,
        metrics_table=metrics_table,
        future_forecast=future_forecast,
        best_model_name=best_model_name,
        train_years=train_df["annee"].astype(int).tolist(),
        test_years=test_df["annee"].astype(int).tolist(),
        notes=notes,
    )


def build_forecast_chart(result: MLForecastResult) -> go.Figure:
    """Plot observed annual totals, chronological test predictions, and horizon."""
    target_label = TARGET_LABELS.get(result.target, result.target)
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=result.annual_series["annee"],
            y=result.annual_series["y"],
            mode="lines+markers",
            name="Observé réel (DW)",
            line={"width": 2.5},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=result.test_predictions["annee"],
            y=result.test_predictions["Naïf"],
            mode="lines+markers",
            name="Baseline Naïf (Test)",
            line={"dash": "dot"},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=result.test_predictions["annee"],
            y=result.test_predictions["Ridge"],
            mode="lines+markers",
            name="Ridge (Test)",
            line={"dash": "dash"},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=result.test_predictions["annee"],
            y=result.test_predictions["RandomForest"],
            mode="lines+markers",
            name="Random Forest (Test)",
            line={"dash": "dashdot"},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=result.future_forecast["annee"],
            y=result.future_forecast["Prevision"],
            mode="lines+markers",
            name=f"Projection ({result.best_model_name})",
            marker={"symbol": "diamond", "size": 9},
        )
    )

    split_year = result.test_years[0]
    fig.add_vline(
        x=split_year - 0.5,
        line_dash="dot",
        line_color="gray",
        annotation_text="Début jeu de test",
    )
    fig.update_layout(
        title=f"Prévision chronologique — {target_label}",
        xaxis_title="Année",
        yaxis_title=target_label,
        template="plotly_white",
        hovermode="x unified",
        margin={"l": 50, "r": 25, "t": 55, "b": 50},
    )
    return fig
