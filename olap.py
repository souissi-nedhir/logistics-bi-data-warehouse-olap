# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""OLAP multidimensional cube engine powered by Atoti 6.2.4.

Academic/non-commercial usage notice:
    Atoti Community Edition is used here for academic/non-commercial evaluation.
    EULA banner suppression is configured before importing atoti.
"""

from __future__ import annotations

import os
import socket
import time
from typing import Any, Callable

os.environ.setdefault("ATOTI_HIDE_EULA_MESSAGE", "True")

import atoti as tt
import pandas as pd

from config import DBConfig
from dashboard import load_analysis_data

DEFAULT_MEASURES = [
    "Nb_Livraisons",
    "Qte_Totale",
    "Prix_Total",
    "Duree_Moyenne_Sec",
]

LEVEL_MAP: dict[str, tuple[str, str, str]] = {
    "annee": ("Temps", "Temps", "annee"),
    "trimestre_libelle": ("Temps", "Temps", "trimestre_libelle"),
    "mois": ("Temps", "Temps", "mois"),
    "pays_origine_libelle": ("Pays_Origine", "Pays_Origine", "pays_origine_libelle"),
    "pays_livraison_libelle": ("Pays_Livraison", "Pays_Livraison", "pays_livraison_libelle"),
    "nom_fournisseur": ("Fournisseur", "Fournisseur", "nom_fournisseur"),
}


def _prepare_olap_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize types and non-null defaults required by Atoti hierarchies."""
    required = [
        "livraison_sk",
        "annee",
        "trimestre_libelle",
        "mois",
        "pays_origine_libelle",
        "pays_livraison_libelle",
        "nom_fournisseur",
        "qte",
        "prix_commande",
        "temps_livraison_sec",
    ]
    out = df[required].copy()
    out["livraison_sk"] = pd.to_numeric(out["livraison_sk"], errors="raise").astype("int64")
    out["annee"] = pd.to_numeric(out["annee"], errors="coerce").fillna(0).astype("int64")
    out["mois"] = pd.to_numeric(out["mois"], errors="coerce").fillna(0).astype("int64")
    for text_col in [
        "trimestre_libelle",
        "pays_origine_libelle",
        "pays_livraison_libelle",
        "nom_fournisseur",
    ]:
        out[text_col] = out[text_col].fillna("N/A").astype(str)
        out.loc[out[text_col].str.strip() == "", text_col] = "N/A"
    for num_col in ["qte", "prix_commande", "temps_livraison_sec"]:
        out[num_col] = pd.to_numeric(out[num_col], errors="coerce").fillna(0.0).astype("float64")
    return out


def _find_free_port() -> int:
    """Allocate an available localhost TCP port for Py4J."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class OlapCubeManager:
    """Manages an Atoti session and the Livraisons OLAP cube."""

    def __init__(self, df: pd.DataFrame, cfg: DBConfig | None = None) -> None:
        self._cfg = cfg
        self._source_df = _prepare_olap_dataframe(df)
        self.session: Any = None
        self.table: Any = None
        self.cube: Any = None
        self._started_at: float = 0.0
        self._start_session()

    def _start_session(self) -> None:
        """Start an Atoti session and build the Livraisons cube from _source_df."""
        py4j_port = _find_free_port()
        self.session = tt.Session.start(tt.SessionConfig(port=0), py4j_server_port=py4j_port)
        self.table = self.session.read_pandas(
            self._source_df,
            keys={"livraison_sk"},
            table_name="livraisons",
            default_values={
                "annee": 0,
                "trimestre_libelle": "N/A",
                "mois": 0,
                "pays_origine_libelle": "N/A",
                "pays_livraison_libelle": "N/A",
                "nom_fournisseur": "N/A",
            },
        )
        self.cube = self.session.create_cube(self.table, name="Livraisons", mode="manual")

        h = self.cube.hierarchies
        m = self.cube.measures

        h[("Temps", "Temps")] = [
            self.table["annee"],
            self.table["trimestre_libelle"],
            self.table["mois"],
        ]
        h[("Pays_Origine", "Pays_Origine")] = [self.table["pays_origine_libelle"]]
        h[("Pays_Livraison", "Pays_Livraison")] = [self.table["pays_livraison_libelle"]]
        h[("Fournisseur", "Fournisseur")] = [self.table["nom_fournisseur"]]

        m["Qte_Totale"] = tt.agg.sum(self.table["qte"])
        m["Prix_Total"] = tt.agg.sum(self.table["prix_commande"])
        m["Duree_Moyenne_Sec"] = tt.agg.mean(self.table["temps_livraison_sec"])
        m["Nb_Livraisons"] = tt.agg.count_distinct(self.table["livraison_sk"])
        self._started_at = time.monotonic()

    def is_alive(self) -> bool:
        """Return True if the Atoti JVM server responds to a cheap metadata check."""
        if getattr(self, "session", None) is None or getattr(self, "cube", None) is None:
            return False
        try:
            _ = list(self.session.tables.keys())
            _ = self.cube.measures["Nb_Livraisons"]
            return True
        except Exception:
            return False

    def rebuild(self) -> None:
        """Close any dead session quietly and rebuild the cube (from PostgreSQL when configured)."""
        self.close()
        if self._cfg is not None:
            self._source_df = _prepare_olap_dataframe(load_analysis_data(self._cfg))
        self._start_session()

    def _ensure_session(self) -> None:
        if not self.is_alive():
            self.rebuild()

    def _execute_with_retry(self, op_fn: Callable[[], pd.DataFrame]) -> pd.DataFrame:
        """Ensure session health, run an OLAP operation, and retry once after rebuilding if needed."""
        self._ensure_session()
        try:
            return op_fn()
        except ValueError:
            raise
        except Exception:
            self.rebuild()
            return op_fn()

    def __enter__(self) -> "OlapCubeManager":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        """Shut down the underlying Atoti JVM session cleanly."""
        if getattr(self, "session", None) is not None:
            try:
                self.session.close()
            except Exception:
                pass
            finally:
                self.session = None
                self.table = None
                self.cube = None

    def _run_query(
        self,
        level_keys: list[str],
        measures: list[str] | None = None,
        filter_expr: Any = None,
    ) -> pd.DataFrame:
        selected_measures = measures or DEFAULT_MEASURES
        m_objs = [self.cube.measures[name] for name in selected_measures]
        l_objs = [self.cube.levels[LEVEL_MAP[k]] for k in level_keys]
        raw = self.cube.query(*m_objs, levels=l_objs, filter=filter_expr)
        if raw.empty:
            return pd.DataFrame(columns=[*level_keys, *selected_measures])
        out = raw.reset_index()
        for col in selected_measures:
            if col in out.columns:
                out[col] = pd.to_numeric(out[col], errors="coerce")
        return out

    def rollup(
        self,
        target: str = "Temps_Annee",
        measures: list[str] | None = None,
    ) -> pd.DataFrame:
        """Aggregate cube measures up to the chosen coarse hierarchy level."""
        target_levels: dict[str, list[str]] = {
            "Temps_Annee": ["annee"],
            "Temps_Trimestre": ["annee", "trimestre_libelle"],
            "Pays_Origine": ["pays_origine_libelle"],
            "Pays_Livraison": ["pays_livraison_libelle"],
            "Fournisseur": ["nom_fournisseur"],
        }
        if target not in target_levels:
            raise ValueError(f"Cible de roll-up inconnue : {target}")
        cols = target_levels[target]

        def _op() -> pd.DataFrame:
            res = self._run_query(cols, measures=measures)
            return res.sort_values(cols).reset_index(drop=True)

        return self._execute_with_retry(_op)

    def drilldown(
        self,
        dimension: str = "Temps",
        parent_value: Any = None,
        child_level: str = "Trimestre",
        measures: list[str] | None = None,
    ) -> pd.DataFrame:
        """Drill down from a summary level to a finer granularity."""
        if dimension == "Temps":
            if child_level == "Trimestre":
                cols = ["annee", "trimestre_libelle"]
            elif child_level == "Mois":
                cols = ["annee", "trimestre_libelle", "mois"]
            else:
                raise ValueError(f"Niveau enfant inconnu pour Temps : {child_level}")
        elif dimension in ("Pays_Origine", "Pays_Livraison"):
            cols = [
                "pays_origine_libelle" if dimension == "Pays_Origine" else "pays_livraison_libelle",
                "nom_fournisseur",
            ]
        else:
            raise ValueError(f"Dimension drill-down inconnue : {dimension}")

        def _op() -> pd.DataFrame:
            l = self.cube.levels
            filter_expr = None
            if dimension == "Temps" and parent_value is not None:
                filter_expr = l[LEVEL_MAP["annee"]] == int(parent_value)
            elif dimension == "Pays_Origine" and parent_value is not None:
                filter_expr = l[LEVEL_MAP["pays_origine_libelle"]] == str(parent_value)
            elif dimension == "Pays_Livraison" and parent_value is not None:
                filter_expr = l[LEVEL_MAP["pays_livraison_libelle"]] == str(parent_value)

            res = self._run_query(cols, measures=measures, filter_expr=filter_expr)
            return res.sort_values(cols).reset_index(drop=True)

        return self._execute_with_retry(_op)

    def slice_cube(
        self,
        slice_dimension: str,
        slice_value: int | str,
        display_level: str = "nom_fournisseur",
        measures: list[str] | None = None,
    ) -> pd.DataFrame:
        """Fix a single dimension value (Slice) and analyze across display_level."""
        dim_to_level = {
            "Temps_Annee": ("annee", int),
            "Pays_Origine": ("pays_origine_libelle", str),
            "Pays_Livraison": ("pays_livraison_libelle", str),
            "Fournisseur": ("nom_fournisseur", str),
        }
        if slice_dimension not in dim_to_level:
            raise ValueError(f"Dimension de slice inconnue : {slice_dimension}")
        if display_level not in LEVEL_MAP:
            raise ValueError(f"Niveau d'affichage inconnu : {display_level}")

        level_key, caster = dim_to_level[slice_dimension]

        def _op() -> pd.DataFrame:
            filter_expr = self.cube.levels[LEVEL_MAP[level_key]] == caster(slice_value)
            res = self._run_query([display_level], measures=measures, filter_expr=filter_expr)
            if not res.empty and "Prix_Total" in res.columns:
                res = res.sort_values("Prix_Total", ascending=False).reset_index(drop=True)
            return res

        return self._execute_with_retry(_op)

    def dice_cube(
        self,
        years: list[int] | None = None,
        origin_countries: list[str] | None = None,
        dest_countries: list[str] | None = None,
        suppliers: list[str] | None = None,
        levels: list[str] | None = None,
        measures: list[str] | None = None,
    ) -> pd.DataFrame:
        """Combine multiple dimension filters (Dice) and aggregate over chosen levels."""
        target_levels = levels or ["annee", "pays_origine_libelle"]
        for lvl in target_levels:
            if lvl not in LEVEL_MAP:
                raise ValueError(f"Niveau inconnu : {lvl}")

        def _op() -> pd.DataFrame:
            l = self.cube.levels
            clauses = []
            if years:
                clauses.append(l[LEVEL_MAP["annee"]].isin(*[int(y) for y in years]))
            if origin_countries:
                clauses.append(
                    l[LEVEL_MAP["pays_origine_libelle"]].isin(*[str(c) for c in origin_countries])
                )
            if dest_countries:
                clauses.append(
                    l[LEVEL_MAP["pays_livraison_libelle"]].isin(*[str(c) for c in dest_countries])
                )
            if suppliers:
                clauses.append(l[LEVEL_MAP["nom_fournisseur"]].isin(*[str(s) for s in suppliers]))

            filter_expr = None
            for clause in clauses:
                filter_expr = clause if filter_expr is None else (filter_expr & clause)

            res = self._run_query(target_levels, measures=measures, filter_expr=filter_expr)
            return res.sort_values(target_levels).reset_index(drop=True)

        return self._execute_with_retry(_op)

    def pivot_cube(
        self,
        index_col: str,
        columns_col: str,
        value_col: str = "Prix_Total",
        years: list[int] | None = None,
    ) -> pd.DataFrame:
        """Query the cube with retry protection and return a 2D pivot table."""
        base_dice = self.dice_cube(
            years=years,
            levels=[index_col, columns_col],
            measures=[value_col],
        )
        return self.build_pivot_table(
            base_dice,
            index_col=index_col,
            columns_col=columns_col,
            value_col=value_col,
        )

    @staticmethod
    def build_pivot_table(
        df_result: pd.DataFrame,
        index_col: str,
        columns_col: str,
        value_col: str = "Prix_Total",
    ) -> pd.DataFrame:
        """Pivot an OLAP query result into a 2D cross-tabulation."""
        if df_result.empty:
            return pd.DataFrame()
        return pd.pivot_table(
            df_result,
            index=index_col,
            columns=columns_col,
            values=value_col,
            aggfunc="sum",
            fill_value=0.0,
        )


def create_olap_manager(cfg: DBConfig) -> OlapCubeManager:
    """Load analytical DW view from PostgreSQL and initialize OlapCubeManager."""
    df = load_analysis_data(cfg)
    return OlapCubeManager(df, cfg=cfg)
