"""Tests verifying Atoti OLAP operations against PostgreSQL DW SQL ground truth."""

from __future__ import annotations

import pandas as pd
import pytest

from config import load_db_config
from db import fetch_dataframe
from tests.conftest import requires_projet3


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_olap_operations_match_sql_ground_truth(ensure_projet3_dw: None) -> None:
    from olap import create_olap_manager

    cfg = load_db_config()
    with create_olap_manager(cfg) as mgr:
        # 1. Roll-up by Year vs SQL
        ru = mgr.rollup("Temps_Annee")
        sql_years = fetch_dataframe(
            cfg,
            """
            SELECT annee,
                   COUNT(*) AS nb_livraisons,
                   SUM(qte)::double precision AS qte_totale,
                   SUM(prix_commande)::double precision AS prix_total
            FROM dw.v_livraisons_analyse
            GROUP BY annee
            ORDER BY annee;
            """,
        )
        assert len(ru) == 30
        assert len(ru) == len(sql_years)
        merged_ru = ru.merge(sql_years, on="annee")
        assert (merged_ru["Nb_Livraisons"] == merged_ru["nb_livraisons"]).all()
        assert (merged_ru["Qte_Totale"] - merged_ru["qte_totale"]).abs().max() < 1e-2
        assert (merged_ru["Prix_Total"] - merged_ru["prix_total"]).abs().max() < 1e-2

        # 2. Drill-down Year -> Quarter -> Month for year 2007 vs SQL
        dd = mgr.drilldown(dimension="Temps", parent_value=2007, child_level="Mois")
        sql_2007 = fetch_dataframe(
            cfg,
            """
            SELECT annee, trimestre_libelle, mois,
                   COUNT(*) AS nb_livraisons,
                   SUM(prix_commande)::double precision AS prix_total
            FROM dw.v_livraisons_analyse
            WHERE annee = 2007
            GROUP BY annee, trimestre_libelle, mois
            ORDER BY annee, trimestre_libelle, mois;
            """,
        )
        assert len(dd) == len(sql_2007)
        assert int(dd["Nb_Livraisons"].sum()) == int(sql_2007["nb_livraisons"].sum())
        assert abs(float(dd["Prix_Total"].sum()) - float(sql_2007["prix_total"].sum())) < 1e-2

        # 3. Slice on Pays_Origine = 'Pays 99' across Suppliers vs SQL
        sl = mgr.slice_cube(
            slice_dimension="Pays_Origine",
            slice_value="Pays 99",
            display_level="nom_fournisseur",
        )
        sql_slice = fetch_dataframe(
            cfg,
            """
            SELECT nom_fournisseur,
                   COUNT(*) AS nb_livraisons,
                   SUM(qte)::double precision AS qte_totale
            FROM dw.v_livraisons_analyse
            WHERE pays_origine_libelle = 'Pays 99'
            GROUP BY nom_fournisseur;
            """,
        )
        assert len(sl) == len(sql_slice)
        assert int(sl["Nb_Livraisons"].sum()) == int(sql_slice["nb_livraisons"].sum())
        assert abs(float(sl["Qte_Totale"].sum()) - float(sql_slice["qte_totale"].sum())) < 1e-2

        # 4. Dice on years [2006, 2007] & origin ['Pays 1', 'Pays 99'] vs SQL + pivot check
        dc = mgr.dice_cube(
            years=[2006, 2007],
            origin_countries=["Pays 1", "Pays 99"],
            levels=["annee", "pays_origine_libelle"],
        )
        sql_dice = fetch_dataframe(
            cfg,
            """
            SELECT annee, pays_origine_libelle,
                   COUNT(*) AS nb_livraisons,
                   SUM(prix_commande)::double precision AS prix_total
            FROM dw.v_livraisons_analyse
            WHERE annee IN (2006, 2007)
              AND pays_origine_libelle IN ('Pays 1', 'Pays 99')
            GROUP BY annee, pays_origine_libelle
            ORDER BY annee, pays_origine_libelle;
            """,
        )
        assert len(dc) == len(sql_dice)
        assert int(dc["Nb_Livraisons"].sum()) == int(sql_dice["nb_livraisons"].sum())
        assert abs(float(dc["Prix_Total"].sum()) - float(sql_dice["prix_total"].sum())) < 1e-2

        piv = mgr.build_pivot_table(dc, index_col="annee", columns_col="pays_origine_libelle")
        assert isinstance(piv, pd.DataFrame)
        assert not piv.empty


@pytest.mark.integration
@pytest.mark.projet3
@requires_projet3
def test_olap_auto_recovery_after_closed_session_and_filter_removal(ensure_projet3_dw: None) -> None:
    from olap import create_olap_manager

    cfg = load_db_config()
    sql_years = fetch_dataframe(
        cfg,
        """
        SELECT annee,
               COUNT(*) AS nb_livraisons,
               SUM(qte)::double precision AS qte_totale,
               SUM(prix_commande)::double precision AS prix_total
        FROM dw.v_livraisons_analyse
        GROUP BY annee
        ORDER BY annee;
        """,
    )

    mgr = create_olap_manager(cfg)
    try:
        # Simulate UI flow: filtered Dice, then remove all filters
        filtered_dc = mgr.dice_cube(
            years=[2006, 2007],
            origin_countries=["Pays 1", "Pays 99"],
            levels=["annee", "pays_origine_libelle"],
        )
        assert not filtered_dc.empty

        unfiltered_dc = mgr.dice_cube(
            years=None,
            origin_countries=None,
            dest_countries=None,
            suppliers=None,
            levels=["annee"],
        )
        assert len(unfiltered_dc) == 30
        assert int(unfiltered_dc["Nb_Livraisons"].sum()) == 4999

        # Force-close underlying Atoti JVM session (stale cached session scenario)
        mgr.session.close()

        # Roll-up must recover automatically and match SQL ground truth
        ru = mgr.rollup("Temps_Annee")
        assert len(ru) == len(sql_years)
        merged = ru.merge(sql_years, on="annee")
        assert (merged["Nb_Livraisons"] == merged["nb_livraisons"]).all()
        assert (merged["Prix_Total"] - merged["prix_total"]).abs().max() < 1e-2

        # Also verify recovery for Dice, Drill-down, Slice, and Pivot after another dead session
        mgr.session.close()
        dc_after = mgr.dice_cube(years=None, levels=["annee"])
        assert int(dc_after["Nb_Livraisons"].sum()) == 4999

        mgr.session.close()
        dd_after = mgr.drilldown(dimension="Temps", parent_value=2007, child_level="Trimestre")
        assert not dd_after.empty

        mgr.session.close()
        sl_after = mgr.slice_cube("Pays_Origine", "Pays 99", display_level="nom_fournisseur")
        assert not sl_after.empty

        mgr.session.close()
        piv_after = mgr.pivot_cube(
            index_col="annee",
            columns_col="pays_origine_libelle",
            years=[2006, 2007],
        )
        assert not piv_after.empty
    finally:
        mgr.close()
