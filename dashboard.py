# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""Dashboard data loading, filtering, KPIs, and Plotly visualizations.

Only the three graded chart families are provided here:
1. Temporal trend line chart (preserving missing-year gaps with connectgaps=False)
2. Distribution histogram (delivery duration, quantity, or order price)
3. Top-N ranking bar chart (supplier, origin country, or destination country)
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import DBConfig
from db import fetch_dataframe

ANALYSIS_QUERY = """
SELECT
    livraison_sk,
    source_id,
    temps_sk,
    date_complete,
    annee,
    trimestre,
    trimestre_libelle,
    mois,
    mois_libelle,
    jour,
    jour_libelle,
    jour_semaine,
    heure_livraison,
    heure_jour,
    fournisseur_sk,
    nom_fournisseur,
    derniere_adresse_observee,
    adresse_fournisseur_source,
    pays_origine_sk,
    code_pays_origine,
    pays_origine_libelle,
    est_pays_origine_special,
    pays_livraison_sk,
    code_pays_livraison,
    pays_livraison_libelle,
    est_pays_livraison_special,
    temps_livraison_brut,
    temps_livraison_sec,
    flag_duree_anomalie,
    qte,
    prix_commande
FROM dw.v_livraisons_analyse
ORDER BY date_complete, heure_livraison, source_id;
"""

METRIC_LABELS: dict[str, str] = {
    "prix_commande": "PrixCommande total (unité source)",
    "qte": "Quantité totale (unité source)",
    "nb_livraisons": "Nombre de livraisons",
    "temps_livraison_sec": "Durée moyenne de livraison (secondes)",
}

DIMENSION_LABELS: dict[str, str] = {
    "nom_fournisseur": "Fournisseur",
    "pays_origine_libelle": "Pays d'origine (ID source)",
    "pays_livraison_libelle": "Pays de livraison (ID source)",
}

INT_COLUMNS = [
    "livraison_sk",
    "source_id",
    "temps_sk",
    "annee",
    "trimestre",
    "mois",
    "jour",
    "heure_jour",
    "fournisseur_sk",
    "pays_origine_sk",
    "code_pays_origine",
    "pays_livraison_sk",
    "code_pays_livraison",
]

FLOAT_COLUMNS = [
    "temps_livraison_sec",
    "qte",
    "prix_commande",
]


def normalize_analysis_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Convert PostgreSQL Decimal/date objects into clean numeric/datetime types."""
    if df.empty:
        return df.copy()
    out = df.copy()
    for col in INT_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("Int64")
    for col in FLOAT_COLUMNS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype(float)
    if "date_complete" in out.columns:
        out["date_complete"] = pd.to_datetime(out["date_complete"])
    return out


def load_analysis_data(cfg: DBConfig) -> pd.DataFrame:
    """Load the analytical view dw.v_livraisons_analyse from PostgreSQL."""
    raw_df = fetch_dataframe(cfg, ANALYSIS_QUERY)
    return normalize_analysis_dataframe(raw_df)


def get_filter_options(df: pd.DataFrame) -> dict[str, list]:
    """Return sorted filter options for period, supplier, origin, and destination."""
    if df.empty:
        return {
            "years": [],
            "suppliers": [],
            "origin_countries": [],
            "dest_countries": [],
        }
    years = sorted(int(y) for y in df["annee"].dropna().unique())
    suppliers = sorted(str(s) for s in df["nom_fournisseur"].dropna().unique())
    origin_countries = [
        x[1]
        for x in sorted(
            {
                (int(c), str(lbl))
                for c, lbl in zip(df["code_pays_origine"], df["pays_origine_libelle"])
                if pd.notna(c)
            }
        )
    ]
    dest_countries = [
        x[1]
        for x in sorted(
            {
                (int(c), str(lbl))
                for c, lbl in zip(df["code_pays_livraison"], df["pays_livraison_libelle"])
                if pd.notna(c)
            }
        )
    ]
    return {
        "years": years,
        "suppliers": suppliers,
        "origin_countries": origin_countries,
        "dest_countries": dest_countries,
    }


def filter_analysis_data(
    df: pd.DataFrame,
    years: list[int] | None = None,
    suppliers: list[str] | None = None,
    origin_countries: list[str] | None = None,
    dest_countries: list[str] | None = None,
) -> pd.DataFrame:
    """Filter delivery records by any combination of the four dashboard dimensions."""
    if df.empty:
        return df.copy()

    mask = pd.Series(True, index=df.index)
    if years:
        mask &= df["annee"].isin(years)
    if suppliers:
        mask &= df["nom_fournisseur"].isin(suppliers)
    if origin_countries:
        mask &= df["pays_origine_libelle"].isin(origin_countries)
    if dest_countries:
        mask &= df["pays_livraison_libelle"].isin(dest_countries)
    return df.loc[mask].copy()


def compute_kpis(df: pd.DataFrame) -> dict[str, float | int]:
    """Compute core dashboard KPIs from a filtered DataFrame."""
    if df.empty:
        return {
            "nb_livraisons": 0,
            "qte_totale": 0.0,
            "prix_total": 0.0,
            "temps_moyen_sec": 0.0,
            "nb_fournisseurs": 0,
        }
    return {
        "nb_livraisons": int(len(df)),
        "qte_totale": float(df["qte"].sum()),
        "prix_total": float(df["prix_commande"].sum()),
        "temps_moyen_sec": float(df["temps_livraison_sec"].mean()),
        "nb_fournisseurs": int(df["nom_fournisseur"].nunique()),
    }


def _aggregate_series(df: pd.DataFrame, group_cols: list[str], metric: str) -> pd.DataFrame:
    """Aggregate a DataFrame by group_cols for the requested dashboard metric."""
    if metric == "nb_livraisons":
        return df.groupby(group_cols, as_index=False).size().rename(columns={"size": metric})
    if metric == "temps_livraison_sec":
        return df.groupby(group_cols, as_index=False)["temps_livraison_sec"].mean()
    return df.groupby(group_cols, as_index=False)[metric].sum()


def build_trend_line_chart(
    df: pd.DataFrame,
    metric: str = "prix_commande",
    granularity: str = "Année",
) -> go.Figure:
    """Build a temporal line chart preserving missing-year gaps (no zero-fill)."""
    metric_label = METRIC_LABELS.get(metric, metric)
    fig = go.Figure()

    if df.empty:
        fig.update_layout(
            title=f"Évolution temporelle — {metric_label}",
            annotations=[
                {
                    "text": "Aucune donnée pour les filtres sélectionnés.",
                    "xref": "paper",
                    "yref": "paper",
                    "showarrow": False,
                    "font": {"size": 14},
                }
            ],
        )
        return fig

    if granularity == "Année":
        agg = _aggregate_series(df, ["annee"], metric)
        min_year = int(agg["annee"].min())
        max_year = int(agg["annee"].max())
        full_years = pd.DataFrame({"annee": list(range(min_year, max_year + 1))})
        merged = full_years.merge(agg, on="annee", how="left")
        # Keep missing years as None/NaN so Plotly breaks the line instead of zero-filling
        y_vals = [None if pd.isna(v) else float(v) for v in merged[metric]]
        x_vals = [int(y) for y in merged["annee"]]
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=y_vals,
                mode="lines+markers",
                connectgaps=False,
                name=metric_label,
                line={"width": 2.5},
                marker={"size": 6},
            )
        )
        fig.update_xaxes(title_text="Année (les coupures indiquent des années absentes de la source)", dtick=2)
    elif granularity == "Trimestre":
        agg = _aggregate_series(df, ["annee", "trimestre"], metric).sort_values(["annee", "trimestre"])
        x_vals = [f"{int(a)}-T{int(t)}" for a, t in zip(agg["annee"], agg["trimestre"])]
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=agg[metric].astype(float).tolist(),
                mode="lines+markers",
                connectgaps=False,
                name=metric_label,
            )
        )
        fig.update_xaxes(title_text="Trimestre")
    else:
        agg = _aggregate_series(df, ["mois"], metric).sort_values("mois")
        month_names = {
            1: "Jan", 2: "Fév", 3: "Mar", 4: "Avr", 5: "Mai", 6: "Juin",
            7: "Juil", 8: "Août", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Déc",
        }
        x_vals = [month_names.get(int(m), str(m)) for m in agg["mois"]]
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=agg[metric].astype(float).tolist(),
                mode="lines+markers",
                name=metric_label,
            )
        )
        fig.update_xaxes(title_text="Mois calendaire (cumul inter-annuel)")

    fig.update_layout(
        title=f"Tendance temporelle ({granularity}) — {metric_label}",
        yaxis_title=metric_label,
        template="plotly_white",
        hovermode="x unified",
        margin={"l": 50, "r": 25, "t": 55, "b": 55},
    )
    return fig


def build_distribution_histogram(
    df: pd.DataFrame,
    column: str = "temps_livraison_sec",
    nbins: int = 35,
) -> go.Figure:
    """Build a histogram showing the distribution of a numeric delivery measure."""
    col_titles = {
        "temps_livraison_sec": "Durée de livraison (secondes)",
        "qte": "Quantité (unité source)",
        "prix_commande": "PrixCommande (unité source)",
    }
    x_label = col_titles.get(column, column)

    if df.empty or column not in df.columns:
        fig = go.Figure()
        fig.update_layout(title=f"Distribution — {x_label}")
        return fig

    fig = px.histogram(
        df,
        x=column,
        nbins=nbins,
        title=f"Distribution statistique : {x_label}",
        labels={column: x_label, "count": "Nombre de livraisons"},
        template="plotly_white",
    )
    fig.update_layout(
        yaxis_title="Nombre de livraisons",
        bargap=0.05,
        margin={"l": 50, "r": 25, "t": 55, "b": 50},
    )
    return fig


def build_ranking_bar_chart(
    df: pd.DataFrame,
    dimension: str = "nom_fournisseur",
    metric: str = "prix_commande",
    top_n: int = 10,
) -> go.Figure:
    """Build a horizontal Top-N bar chart by supplier or country ID."""
    dim_label = DIMENSION_LABELS.get(dimension, dimension)
    metric_label = METRIC_LABELS.get(metric, metric)

    if df.empty or dimension not in df.columns:
        fig = go.Figure()
        fig.update_layout(title=f"Top {top_n} {dim_label} — {metric_label}")
        return fig

    agg = _aggregate_series(df, [dimension], metric)
    top_df = agg.sort_values(metric, ascending=False).head(top_n).sort_values(metric, ascending=True)

    fig = px.bar(
        top_df,
        x=metric,
        y=dimension,
        orientation="h",
        title=f"Top {min(top_n, len(top_df))} — {dim_label} par {metric_label}",
        labels={dimension: dim_label, metric: metric_label},
        template="plotly_white",
        text_auto=".3s",
    )
    fig.update_layout(
        margin={"l": 120, "r": 25, "t": 55, "b": 50},
        yaxis={"categoryorder": "total ascending"},
    )
    return fig
