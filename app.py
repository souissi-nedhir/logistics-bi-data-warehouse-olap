# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""Streamlit interactive BI platform for Projet3 (Suppliers & Deliveries).

This module handles presentation and user interaction only.
All database, ETL, dashboard, OLAP, and ML logic resides in dedicated modules.
"""

from __future__ import annotations

import io
import os
import time
from pathlib import Path

os.environ.setdefault("ATOTI_HIDE_EULA_MESSAGE", "True")

import pandas as pd
import streamlit as st

from config import DBConfig, DEFAULT_CSV_PATH, list_workspace_csv_files, load_db_config
from dashboard import (
    DIMENSION_LABELS,
    METRIC_LABELS,
    build_distribution_histogram,
    build_ranking_bar_chart,
    build_trend_line_chart,
    compute_kpis,
    filter_analysis_data,
    get_filter_options,
    load_analysis_data,
)
from db import get_table_counts, fetch_etl_history, init_dw_schema, test_connection
from etl import ETLResult, preview_csv, run_etl
from ml import TARGET_LABELS, build_forecast_chart, run_chronological_forecast
from olap import DEFAULT_MEASURES, OlapCubeManager, create_olap_manager

SECTIONS = [
    "1. Configuration PostgreSQL",
    "2. Sources de données",
    "3. Pipeline ETL (pygrametl)",
    "4. Tableau de bord analytique",
    "5. Analyse OLAP (Atoti)",
    "6. Automatisation complète",
    "7. Prévision ML (Bonus)",
]


def _export_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame to UTF-8 CSV bytes using ';' delimiter."""
    return df.to_csv(index=False, sep=";").encode("utf-8")


def _export_excel_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame to an in-memory Excel workbook."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Resultats")
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def _cached_analysis_data(
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    cache_version: int,
) -> pd.DataFrame:
    _ = cache_version
    cfg = DBConfig(host=host, port=port, database=database, user=user, password=password)
    return load_analysis_data(cfg)


@st.cache_resource(show_spinner="Démarrage du cube OLAP Atoti...")
def _get_olap_manager(
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
) -> OlapCubeManager:
    cfg = DBConfig(host=host, port=port, database=database, user=user, password=password)
    return create_olap_manager(cfg)


def _init_session_state() -> None:
    if "db_cfg" not in st.session_state:
        st.session_state["db_cfg"] = load_db_config()
    if "data_version" not in st.session_state:
        st.session_state["data_version"] = 0
    if "selected_sources" not in st.session_state:
        st.session_state["selected_sources"] = (
            [DEFAULT_CSV_PATH] if DEFAULT_CSV_PATH.exists() else []
        )
    if "last_etl_result" not in st.session_state:
        st.session_state["last_etl_result"] = None
    if "last_automation_steps" not in st.session_state:
        st.session_state["last_automation_steps"] = []
    if "active_olap_mgr" not in st.session_state:
        st.session_state["active_olap_mgr"] = None
    if "olap_needs_refresh" not in st.session_state:
        st.session_state["olap_needs_refresh"] = False


def _reset_caches() -> None:
    """Clear analytical data cache after ETL without closing the cached Atoti session."""
    _cached_analysis_data.clear()
    st.session_state["data_version"] = st.session_state.get("data_version", 0) + 1
    st.session_state["olap_needs_refresh"] = True


def _refresh_olap_cube(cfg: DBConfig) -> OlapCubeManager:
    """Rebuild the cached Atoti session in place (closing the old session first)."""
    mgr = _get_olap_manager(
        cfg.host,
        cfg.port,
        cfg.database,
        cfg.user,
        cfg.password,
    )
    if (time.monotonic() - getattr(mgr, "_started_at", 0.0)) >= 1.0 or not mgr.is_alive():
        mgr.rebuild()
    st.session_state["active_olap_mgr"] = mgr
    st.session_state["olap_needs_refresh"] = False
    return mgr


def _active_cfg() -> DBConfig:
    return st.session_state["db_cfg"]


def _load_df_safe(cfg: DBConfig) -> pd.DataFrame:
    try:
        return _cached_analysis_data(
            cfg.host,
            cfg.port,
            cfg.database,
            cfg.user,
            cfg.password,
            st.session_state.get("data_version", 0),
        )
    except Exception as exc:
        st.warning(
            f"Impossible de charger la vue analytique depuis PostgreSQL ({exc}). "
            "Vérifiez la configuration et exécutez l'initialisation + l'ETL."
        )
        return pd.DataFrame()


def _render_config_section() -> None:
    st.header("1. Configuration PostgreSQL & Modèle en Étoile")
    cfg = _active_cfg()

    with st.form("pg_config_form"):
        col1, col2, col3 = st.columns(3)
        with col1:
            host = st.text_input("Hôte PostgreSQL", value=cfg.host)
            port = st.number_input("Port", min_value=1, max_value=65535, value=int(cfg.port))
        with col2:
            database = st.text_input("Base cible (DW)", value=cfg.database)
            admin_database = st.text_input("Base d'administration", value=cfg.admin_database)
        with col3:
            user = st.text_input("Utilisateur", value=cfg.user)
            password = st.text_input("Mot de passe", value=cfg.password, type="password")

        submitted = st.form_submit_button("Appliquer la configuration", width="stretch")
        if submitted:
            st.session_state["db_cfg"] = DBConfig(
                host=host.strip() or "localhost",
                port=int(port),
                database=database.strip() or "bi_projet3_dw",
                user=user.strip() or "postgres",
                password=password,
                admin_database=admin_database.strip() or "postgres",
            )
            st.success("Configuration mise à jour en session (le mot de passe reste masqué).")
            cfg = _active_cfg()

    bcol1, bcol2 = st.columns(2)
    with bcol1:
        if st.button("Tester la connexion PostgreSQL", width="stretch"):
            ok, msg = test_connection(cfg, use_admin_db=True)
            if ok:
                st.success(msg)
            else:
                st.error(msg)
    with bcol2:
        if st.button("Créer / Initialiser la base et le schéma DW", width="stretch"):
            ok, msg = init_dw_schema(cfg)
            if ok:
                st.success(msg)
                _reset_caches()
            else:
                st.error(msg)

    st.subheader("État actuel de l'entrepôt de données (`dw`)")
    try:
        counts = get_table_counts(cfg)
        counts_df = pd.DataFrame(
            [{"Table": f"dw.{k}", "Lignes": v} for k, v in counts.items()]
        )
        st.dataframe(counts_df, width="stretch", hide_index=True)
    except Exception as exc:
        st.info(f"Compteurs indisponibles pour le moment : {exc}")

    st.info(
        "**Architecture en étoile :** `dw.fact_livraison` (grain = 1 ligne source de livraison), "
        "`dw.dim_fournisseur`, `dw.dim_pays` (identifiants numériques conservés sous la forme `Pays <id>`), "
        "`dw.dim_temps` et la vue `dw.v_livraisons_analyse`. "
        "Remarque : `derniere_adresse_observee` sur `dw.dim_fournisseur` correspond uniquement à la dernière adresse observée ; "
        "les adresses variant par livraison, l'adresse d'origine de chaque ligne est conservée sur `dw.fact_livraison`."
    )


def _render_sources_section() -> None:
    st.header("2. Sélection & Prévisualisation des Sources de Données")

    workspace_csvs = list_workspace_csv_files()
    ws_labels = {p.name: p for p in workspace_csvs}
    default_ws = [DEFAULT_CSV_PATH.name] if DEFAULT_CSV_PATH.name in ws_labels else []

    chosen_ws = st.multiselect(
        "Fichiers CSV disponibles dans l'espace de travail",
        options=list(ws_labels.keys()),
        default=default_ws,
    )

    uploaded_files = st.file_uploader(
        "Ou importer un ou plusieurs fichiers CSV (séparateur `;`)",
        type=["csv"],
        accept_multiple_files=True,
    )

    sources: list[Path | tuple[str, bytes]] = [ws_labels[name] for name in chosen_ws]
    if uploaded_files:
        for uf in uploaded_files:
            sources.append((uf.name, uf.getvalue()))

    st.session_state["selected_sources"] = sources

    if not sources:
        st.warning("Aucune source sélectionnée. Sélectionnez au moins un fichier CSV.")
        return

    st.success(f"{len(sources)} fichier(s) sélectionné(s) pour l'ETL.")
    for src in sources:
        info = preview_csv(src, max_rows=10)
        with st.expander(
            f"📄 {info['name']} — {info['column_count']} colonnes | {info['raw_row_count']} lignes brutes",
            expanded=True,
        ):
            st.caption(f"Colonnes détectées : {', '.join(info['columns'])}")
            st.dataframe(info["preview_df"], width="stretch", hide_index=True)


def _render_etl_result(res: ETLResult) -> None:
    if res.success:
        st.success(res.message)
    else:
        st.error(res.message)

    val = res.validation
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Lignes brutes", val.raw_rows)
    m2.metric("Analysées", val.parsed_rows)
    m3.metric("Malformées", val.malformed_rows)
    m4.metric("Acceptées", val.accepted_rows)
    m5.metric("Rejetées", val.rejected_rows)
    m6.metric("Chargées (DW)", res.loaded_rows)

    st.caption(
        f"Réconciliation exacte : `{val.raw_rows} = {val.parsed_rows} + {val.malformed_rows}` "
        f"et `{val.parsed_rows} = {val.accepted_rows} + {val.rejected_rows}` | "
        f"Clés étrangères orphelines : `{res.orphan_fk_count}` | "
        "Règle métier documentée : les doublons stricts sur toutes les colonnes (ex. `id=6`, ligne 8) sont rejetés."
    )

    if val.rejected_records:
        rej_df = pd.DataFrame(
            [
                {
                    "Fichier": r.source_file,
                    "Ligne source": r.line_number,
                    "Motif du rejet": r.reason,
                    "Ligne brute": r.raw_record,
                }
                for r in val.rejected_records
            ]
        )
        with st.expander(f"Journal des lignes rejetées ({len(rej_df)})", expanded=True):
            st.dataframe(rej_df, width="stretch", hide_index=True)
            st.download_button(
                label="Télécharger le journal des rejets (CSV)",
                data=_export_csv_bytes(rej_df),
                file_name="rejets_etl.csv",
                mime="text/csv",
                width="stretch",
            )


def _render_etl_section() -> None:
    st.header("3. Pipeline ETL (`pygrametl`)")
    cfg = _active_cfg()
    sources = st.session_state.get("selected_sources", [])

    st.write(f"Sources prêtes pour l'extraction : **{len(sources)} fichier(s)**")
    if st.button("Exécuter l'ETL (Extraction → Validation → Chargement DW)", width="stretch"):
        if not sources:
            st.error("Veuillez sélectionner au moins une source CSV dans l'onglet 2.")
        else:
            prog = st.progress(0.0)
            status_box = st.empty()

            def _cb(pct: float, label: str) -> None:
                prog.progress(min(max(float(pct), 0.0), 1.0))
                status_box.info(label)

            res = run_etl(cfg, sources, progress_cb=_cb)
            st.session_state["last_etl_result"] = res
            if res.success:
                _reset_caches()
            prog.progress(1.0)
            status_box.empty()

    if st.session_state.get("last_etl_result") is not None:
        _render_etl_result(st.session_state["last_etl_result"])

    st.subheader("Historique des exécutions (`dw.etl_run_log`)")
    try:
        hist_df = fetch_etl_history(cfg, limit=15)
        st.dataframe(hist_df, width="stretch", hide_index=True)
    except Exception as exc:
        st.info(f"Historique ETL indisponible : {exc}")


def _render_dashboard_section() -> None:
    st.header("4. Tableau de Bord Analytique")
    cfg = _active_cfg()
    df = _load_df_safe(cfg)
    if df.empty:
        return

    opts = get_filter_options(df)
    st.subheader("Filtres dynamiques")
    f1, f2, f3, f4 = st.columns(4)
    with f1:
        sel_years = st.multiselect("Années", options=opts["years"], default=[])
    with f2:
        sel_suppliers = st.multiselect("Fournisseurs", options=opts["suppliers"], default=[])
    with f3:
        sel_orig = st.multiselect("Pays d'origine", options=opts["origin_countries"], default=[])
    with f4:
        sel_dest = st.multiselect("Pays de livraison", options=opts["dest_countries"], default=[])

    filtered = filter_analysis_data(
        df,
        years=sel_years or None,
        suppliers=sel_suppliers or None,
        origin_countries=sel_orig or None,
        dest_countries=sel_dest or None,
    )

    kpis = compute_kpis(filtered)
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Livraisons", f"{kpis['nb_livraisons']:,}".replace(",", " "))
    k2.metric("Quantité totale (u. source)", f"{kpis['qte_totale']:,.2f}".replace(",", " "))
    k3.metric("PrixCommande total (u. source)", f"{kpis['prix_total']:,.2f}".replace(",", " "))
    k4.metric("Durée moyenne (s)", f"{kpis['temps_moyen_sec']:,.1f}".replace(",", " "))
    k5.metric("Fournisseurs actifs", kpis["nb_fournisseurs"])

    st.caption(
        "Transparence des données : les unités de `Qte` et `PrixCommande` ne sont pas spécifiées dans la source ; "
        "les identifiants pays (`Pays <id>`) sont conservés tels quels sans inventer de noms de pays."
    )

    # Chart 1: Line chart (with missing-year breaks)
    st.subheader("1. Évolution temporelle")
    c1, c2 = st.columns(2)
    with c1:
        trend_metric = st.selectbox(
            "Indicateur de tendance",
            options=list(METRIC_LABELS.keys()),
            format_func=lambda k: METRIC_LABELS[k],
            index=0,
        )
    with c2:
        trend_gran = st.selectbox("Granularité", options=["Année", "Trimestre", "Mois"], index=0)

    fig_line = build_trend_line_chart(filtered, metric=trend_metric, granularity=trend_gran)
    st.plotly_chart(fig_line, width="stretch")
    st.caption(
        "Note méthodologique : les 8 années absentes de `Projet3.csv` (1973, 1976, 1979, 1981, 1984, 1988, 1991, 1995) "
        "apparaissent comme des coupures explicites (aucune interpolation à zéro)."
    )

    # Chart 2 & Chart 3 side-by-side: Histogram & Top-N Bar chart
    left, right = st.columns(2)
    with left:
        st.subheader("2. Distribution statistique")
        hist_col = st.selectbox(
            "Variable à analyser",
            options=["temps_livraison_sec", "qte", "prix_commande"],
            format_func=lambda c: {
                "temps_livraison_sec": "Durée de livraison (secondes)",
                "qte": "Quantité (unité source)",
                "prix_commande": "PrixCommande (unité source)",
            }[c],
        )
        nbins = st.slider("Nombre de classes", min_value=10, max_value=80, value=35, step=5)
        fig_hist = build_distribution_histogram(filtered, column=hist_col, nbins=nbins)
        st.plotly_chart(fig_hist, width="stretch")

    with right:
        st.subheader("3. Classement Top-N")
        bar_dim = st.selectbox(
            "Axe de classement",
            options=list(DIMENSION_LABELS.keys()),
            format_func=lambda k: DIMENSION_LABELS[k],
        )
        bar_metric = st.selectbox(
            "Mesure du classement",
            options=list(METRIC_LABELS.keys()),
            format_func=lambda k: METRIC_LABELS[k],
            key="bar_metric_select",
        )
        top_n = st.slider("Top N", min_value=5, max_value=25, value=10, step=1)
        fig_bar = build_ranking_bar_chart(
            filtered,
            dimension=bar_dim,
            metric=bar_metric,
            top_n=top_n,
        )
        st.plotly_chart(fig_bar, width="stretch")

    st.subheader("Export des données filtrées")
    e1, e2 = st.columns(2)
    with e1:
        st.download_button(
            "Télécharger CSV (données filtrées)",
            data=_export_csv_bytes(filtered),
            file_name="livraisons_filtrees.csv",
            mime="text/csv",
            width="stretch",
        )
    with e2:
        st.download_button(
            "Télécharger Excel (.xlsx)",
            data=_export_excel_bytes(filtered),
            file_name="livraisons_filtrees.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )


def _render_olap_section() -> None:
    st.header("5. Analyse Multidimensionnelle OLAP (`Atoti`)")
    st.caption(
        "Moteur OLAP Atoti 6.2.4 (édition Community — usage académique et non commercial). "
        "Hiérarchies : `Temps` (Année → Trimestre → Mois), `Pays_Origine`, `Pays_Livraison`, `Fournisseur`."
    )
    cfg = _active_cfg()
    df = _load_df_safe(cfg)
    if df.empty:
        return

    if st.session_state.get("olap_needs_refresh", False):
        st.info(
            "Les données de l'entrepôt ont été mises à jour. "
            "Cliquez sur **Initialiser / Actualiser le cube** pour recharger le cube OLAP."
        )

    if st.button("🔄 Initialiser / Actualiser le cube", width="stretch"):
        try:
            _refresh_olap_cube(cfg)
            st.success("Cube OLAP Atoti initialisé et actualisé avec succès.")
        except Exception:
            st.error(
                "Le cube OLAP n'est pas disponible, cliquez sur Initialiser / Actualiser le cube"
            )
            return

    try:
        mgr = _get_olap_manager(
            cfg.host,
            cfg.port,
            cfg.database,
            cfg.user,
            cfg.password,
        )
        st.session_state["active_olap_mgr"] = mgr
    except Exception:
        st.error("Le cube OLAP n'est pas disponible, cliquez sur Initialiser / Actualiser le cube")
        return

    opts = get_filter_options(df)
    op = st.radio(
        "Opération OLAP",
        options=["Roll-up", "Drill-down", "Slice", "Dice", "Tableau croisé (Pivot)"],
        horizontal=True,
    )
    measures = st.multiselect(
        "Mesures OLAP à afficher",
        options=DEFAULT_MEASURES,
        default=DEFAULT_MEASURES,
    )
    if not measures:
        measures = DEFAULT_MEASURES

    olap_df = pd.DataFrame()

    try:
        if op == "Roll-up":
            target = st.selectbox(
                "Niveau d'agrégation (Roll-up)",
                options=["Temps_Annee", "Temps_Trimestre", "Pays_Origine", "Pays_Livraison", "Fournisseur"],
            )
            olap_df = mgr.rollup(target=target, measures=measures)

        elif op == "Drill-down":
            c1, c2, c3 = st.columns(3)
            with c1:
                dd_dim = st.selectbox("Dimension", options=["Temps", "Pays_Origine", "Pays_Livraison"])
            with c2:
                if dd_dim == "Temps":
                    parent_opts = [None] + opts["years"]
                    parent_val = st.selectbox(
                        "Filtrer une année (optionnel)",
                        options=parent_opts,
                        format_func=lambda v: "Toutes les années" if v is None else str(v),
                    )
                elif dd_dim == "Pays_Origine":
                    parent_opts = [None] + opts["origin_countries"]
                    parent_val = st.selectbox(
                        "Filtrer un pays d'origine (optionnel)",
                        options=parent_opts,
                        format_func=lambda v: "Tous les pays" if v is None else str(v),
                    )
                else:
                    parent_opts = [None] + opts["dest_countries"]
                    parent_val = st.selectbox(
                        "Filtrer un pays de livraison (optionnel)",
                        options=parent_opts,
                        format_func=lambda v: "Tous les pays" if v is None else str(v),
                    )
            with c3:
                child_lvl = st.selectbox(
                    "Niveau enfant (Temps)",
                    options=["Trimestre", "Mois"],
                    disabled=(dd_dim != "Temps"),
                )
            olap_df = mgr.drilldown(
                dimension=dd_dim,
                parent_value=parent_val,
                child_level=child_lvl,
                measures=measures,
            )

        elif op == "Slice":
            c1, c2, c3 = st.columns(3)
            with c1:
                sl_dim = st.selectbox(
                    "Dimension fixée (Slice)",
                    options=["Temps_Annee", "Pays_Origine", "Pays_Livraison", "Fournisseur"],
                )
            with c2:
                if sl_dim == "Temps_Annee":
                    sl_val = st.selectbox("Valeur", options=opts["years"], index=len(opts["years"]) - 1)
                elif sl_dim == "Pays_Origine":
                    sl_val = st.selectbox("Valeur", options=opts["origin_countries"])
                elif sl_dim == "Pays_Livraison":
                    sl_val = st.selectbox("Valeur", options=opts["dest_countries"])
                else:
                    sl_val = st.selectbox("Valeur", options=opts["suppliers"])
            with c3:
                disp_lvl = st.selectbox(
                    "Niveau d'analyse",
                    options=["nom_fournisseur", "pays_origine_libelle", "pays_livraison_libelle", "annee"],
                )
            olap_df = mgr.slice_cube(
                slice_dimension=sl_dim,
                slice_value=sl_val,
                display_level=disp_lvl,
                measures=measures,
            )

        elif op == "Dice":
            d1, d2, d3, d4 = st.columns(4)
            with d1:
                d_years = st.multiselect("Années", options=opts["years"], default=opts["years"][-3:])
            with d2:
                d_orig = st.multiselect(
                    "Pays d'origine",
                    options=opts["origin_countries"],
                    default=opts["origin_countries"][:3],
                )
            with d3:
                d_dest = st.multiselect("Pays de livraison", options=opts["dest_countries"], default=[])
            with d4:
                d_supp = st.multiselect("Fournisseurs", options=opts["suppliers"], default=[])
            d_levels = st.multiselect(
                "Niveaux regroupés",
                options=["annee", "trimestre_libelle", "pays_origine_libelle", "pays_livraison_libelle", "nom_fournisseur"],
                default=["annee", "pays_origine_libelle"],
            )
            olap_df = mgr.dice_cube(
                years=d_years or None,
                origin_countries=d_orig or None,
                dest_countries=d_dest or None,
                suppliers=d_supp or None,
                levels=d_levels or ["annee", "pays_origine_libelle"],
                measures=measures,
            )

        else:
            p1, p2, p3 = st.columns(3)
            with p1:
                idx_col = st.selectbox("Lignes", options=["annee", "pays_origine_libelle", "pays_livraison_libelle"], index=0)
            with p2:
                col_candidates = [c for c in ["pays_origine_libelle", "pays_livraison_libelle", "trimestre_libelle"] if c != idx_col]
                col_col = st.selectbox("Colonnes", options=col_candidates, index=0)
            with p3:
                val_col = st.selectbox("Mesure", options=DEFAULT_MEASURES, index=2)
            olap_df = mgr.pivot_cube(
                index_col=idx_col,
                columns_col=col_col,
                value_col=val_col,
                years=opts["years"][-5:],
            ).reset_index()
    except Exception:
        st.error("Le cube OLAP n'est pas disponible, cliquez sur Initialiser / Actualiser le cube")
        return

    st.subheader(f"Résultat OLAP — {op} ({len(olap_df)} lignes)")
    st.dataframe(olap_df, width="stretch", hide_index=True)

    if not olap_df.empty:
        ex1, ex2 = st.columns(2)
        with ex1:
            st.download_button(
                "Exporter résultat OLAP (CSV)",
                data=_export_csv_bytes(olap_df),
                file_name=f"olap_{op.lower().replace(' ', '_')}.csv",
                mime="text/csv",
                width="stretch",
            )
        with ex2:
            st.download_button(
                "Exporter résultat OLAP (Excel)",
                data=_export_excel_bytes(olap_df),
                file_name=f"olap_{op.lower().replace(' ', '_')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )


def _render_automation_section() -> None:
    st.header("6. Automatisation Complète du Pipeline BI")
    st.write(
        "Lancez en un seul clic l'ensemble de la chaîne décisionnelle : "
        "**Connexion PostgreSQL → Initialisation Schéma DW → ETL `pygrametl` → Rechargement Vue Analytique → Rafraîchissement Cube OLAP Atoti**."
    )

    cfg = _active_cfg()
    sources = st.session_state.get("selected_sources", [])

    if st.button("🚀 Exécuter tout le processus", type="primary", width="stretch"):
        steps_log: list[dict[str, str]] = []
        prog = st.progress(0.0)
        status = st.empty()

        # 1. Connection test
        status.info("Étape 1/5 : Test de connexion à PostgreSQL...")
        ok_conn, msg_conn = test_connection(cfg, use_admin_db=True)
        steps_log.append({"Étape": "1. Connexion PostgreSQL", "Statut": "OK" if ok_conn else "ÉCHEC", "Détail": msg_conn})
        prog.progress(0.20)
        if not ok_conn:
            st.session_state["last_automation_steps"] = steps_log
            st.error(msg_conn)
            return

        # 2. Schema init
        status.info("Étape 2/5 : Initialisation de la base `bi_projet3_dw` et du schéma `dw`...")
        ok_schema, msg_schema = init_dw_schema(cfg)
        steps_log.append({"Étape": "2. Schéma DW", "Statut": "OK" if ok_schema else "ÉCHEC", "Détail": msg_schema})
        prog.progress(0.35)
        if not ok_schema:
            st.session_state["last_automation_steps"] = steps_log
            st.error(msg_schema)
            return

        # 3. ETL
        status.info("Étape 3/5 : Exécution de l'ETL `pygrametl`...")
        if not sources:
            steps_log.append({"Étape": "3. ETL pygrametl", "Statut": "ÉCHEC", "Détail": "Aucune source CSV sélectionnée."})
            st.session_state["last_automation_steps"] = steps_log
            st.error("Aucune source CSV sélectionnée.")
            return
        etl_res = run_etl(cfg, sources)
        st.session_state["last_etl_result"] = etl_res
        steps_log.append({"Étape": "3. ETL pygrametl", "Statut": "OK" if etl_res.success else "ÉCHEC", "Détail": etl_res.message})
        prog.progress(0.65)
        if not etl_res.success:
            st.session_state["last_automation_steps"] = steps_log
            st.error(etl_res.message)
            return

        # 4. Reload analytical view
        status.info("Étape 4/5 : Actualisation du cache analytique...")
        _reset_caches()
        df_loaded = _load_df_safe(cfg)
        steps_log.append(
            {
                "Étape": "4. Vue analytique",
                "Statut": "OK" if not df_loaded.empty else "ÉCHEC",
                "Détail": f"{len(df_loaded)} lignes disponibles dans dw.v_livraisons_analyse.",
            }
        )
        prog.progress(0.80)

        # 5. Refresh Atoti OLAP cube
        status.info("Étape 5/5 : Construction et vérification du cube OLAP Atoti...")
        try:
            mgr = _refresh_olap_cube(cfg)
            ru = mgr.rollup("Temps_Annee")
            steps_log.append(
                {
                    "Étape": "5. Cube OLAP Atoti",
                    "Statut": "OK",
                    "Détail": f"Cube actif : {len(ru)} années agrégées, {int(ru['Nb_Livraisons'].sum())} livraisons.",
                }
            )
            prog.progress(1.0)
            status.success("Processus BI complet exécuté avec succès !")
        except Exception as exc:
            steps_log.append({"Étape": "5. Cube OLAP Atoti", "Statut": "ÉCHEC", "Détail": str(exc)})
            status.error(f"Erreur OLAP : {exc}")

        st.session_state["last_automation_steps"] = steps_log

    if st.session_state.get("last_automation_steps"):
        st.subheader("Journal d'automatisation")
        st.dataframe(
            pd.DataFrame(st.session_state["last_automation_steps"]),
            width="stretch",
            hide_index=True,
        )


def _render_ml_section() -> None:
    st.header("7. Prévision Chronologique (Bonus ML)")
    cfg = _active_cfg()
    df = _load_df_safe(cfg)
    if df.empty:
        return

    c1, c2 = st.columns(2)
    with c1:
        target = st.selectbox(
            "Variable cible annuelle",
            options=list(TARGET_LABELS.keys()),
            format_func=lambda k: TARGET_LABELS[k],
        )
    last_observed_year = int(df["annee"].dropna().max())
    with c2:
        horizon = st.slider(
            f"Horizon de projection (années après {last_observed_year})",
            min_value=1,
            max_value=5,
            value=3,
        )

    result = run_chronological_forecast(df, target=target, horizon_years=horizon)
    st.success(
        f"Découpage chronologique strict : **{len(result.train_years)} années d'entraînement** "
        f"({result.train_years[0]}–{result.train_years[-1]}) → "
        f"**{len(result.test_years)} années de test** ({result.test_years[0]}–{result.test_years[-1]}). "
        f"Meilleur modèle (RMSE test minimal) : **{result.best_model_name}**."
    )

    st.plotly_chart(build_forecast_chart(result), width="stretch")

    mcol1, mcol2 = st.columns(2)
    with mcol1:
        st.subheader("Comparaison sur le jeu de test")
        st.dataframe(result.metrics_table, width="stretch", hide_index=True)
    with mcol2:
        st.subheader("Projections futures")
        st.dataframe(result.future_forecast, width="stretch", hide_index=True)

    for note in result.notes:
        st.info(note)


def main() -> None:
    st.set_page_config(
        page_title="BI Livraisons — Entrepôt & OLAP",
        page_icon="📦",
        layout="wide",
    )
    _init_session_state()

    with st.sidebar:
        st.title("📦 Projet BI 2026")
        st.caption("Entrepôt PostgreSQL • ETL pygrametl • Cube Atoti")
        section = st.radio("Navigation", options=SECTIONS, index=0)
        st.divider()
        cfg = _active_cfg()
        st.caption(f"Serveur : `{cfg.host}:{cfg.port}` | Base : `{cfg.database}`")
        st.caption("Binôme : Nedhir Souissi & Dhia Khemiri — 3 BI2 (LE&BI, ISG Tunis)")

    if section == SECTIONS[0]:
        _render_config_section()
    elif section == SECTIONS[1]:
        _render_sources_section()
    elif section == SECTIONS[2]:
        _render_etl_section()
    elif section == SECTIONS[3]:
        _render_dashboard_section()
    elif section == SECTIONS[4]:
        _render_olap_section()
    elif section == SECTIONS[5]:
        _render_automation_section()
    else:
        _render_ml_section()


if __name__ == "__main__":
    main()
