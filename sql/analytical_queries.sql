-- ============================================================================
-- Analytical & Verification SQL Queries — Logistics Data Warehouse (dw)
-- Database: bi_projet3_dw | Schema: dw
-- Read-only queries verified against sql/create_dw.sql and dw.v_livraisons_analyse
-- ============================================================================

-- 1. Core Table Row Counts (Warehouse Inventory)
SELECT 'dw.dim_fournisseur' AS table_name, COUNT(*) AS row_count FROM dw.dim_fournisseur
UNION ALL
SELECT 'dw.dim_pays', COUNT(*) FROM dw.dim_pays
UNION ALL
SELECT 'dw.dim_temps', COUNT(*) FROM dw.dim_temps
UNION ALL
SELECT 'dw.fact_livraison', COUNT(*) FROM dw.fact_livraison
UNION ALL
SELECT 'dw.etl_run_log', COUNT(*) FROM dw.etl_run_log
ORDER BY table_name;

-- 2. Foreign-Key Orphan Integrity Check (Expected: 0)
SELECT COUNT(*) AS orphan_fk_count
FROM dw.fact_livraison f
LEFT JOIN dw.dim_fournisseur sup ON f.fournisseur_sk = sup.fournisseur_sk
LEFT JOIN dw.dim_pays po ON f.pays_origine_sk = po.pays_sk
LEFT JOIN dw.dim_pays pl ON f.pays_livraison_sk = pl.pays_sk
LEFT JOIN dw.dim_temps t ON f.temps_sk = t.temps_sk
WHERE sup.fournisseur_sk IS NULL
   OR po.pays_sk IS NULL
   OR pl.pays_sk IS NULL
   OR t.temps_sk IS NULL;

-- 3. Global Business KPIs & Exact Reconciliation Totals
SELECT
    COUNT(*) AS nb_livraisons,
    COUNT(DISTINCT fournisseur_sk) AS nb_fournisseurs_actifs,
    SUM(qte) AS qte_totale,
    SUM(prix_commande) AS prix_commande_total,
    ROUND(AVG(temps_livraison_sec), 2) AS duree_moyenne_sec,
    COUNT(*) FILTER (WHERE flag_duree_anomalie) AS nb_durees_anormales
FROM dw.fact_livraison;

-- 4. Annual Time-Series Aggregation (Observed Years Only)
SELECT
    annee,
    COUNT(*) AS nb_livraisons,
    SUM(qte) AS qte_totale,
    SUM(prix_commande) AS prix_total,
    ROUND(AVG(temps_livraison_sec), 2) AS duree_moyenne_sec
FROM dw.v_livraisons_analyse
GROUP BY annee
ORDER BY annee;

-- 5. Missing Calendar Years Detection (Gaps Between Min and Max Observed Year)
WITH bounds AS (
    SELECT MIN(annee) AS min_year, MAX(annee) AS max_year FROM dw.dim_temps
),
calendar_years AS (
    SELECT generate_series(min_year::INTEGER, max_year::INTEGER) AS annee FROM bounds
)
SELECT c.annee AS missing_year
FROM calendar_years c
LEFT JOIN (SELECT DISTINCT annee FROM dw.dim_temps) obs ON c.annee = obs.annee
WHERE obs.annee IS NULL
ORDER BY c.annee;

-- 6. Top 10 Suppliers by Total Order Value (PrixCommande)
SELECT
    nom_fournisseur,
    COUNT(*) AS nb_livraisons,
    SUM(qte) AS qte_totale,
    SUM(prix_commande) AS prix_total,
    ROUND(AVG(temps_livraison_sec), 1) AS duree_moyenne_sec
FROM dw.v_livraisons_analyse
GROUP BY nom_fournisseur
ORDER BY prix_total DESC
LIMIT 10;

-- 7. Top 15 Origin -> Destination Country Corridors
SELECT
    pays_origine_libelle,
    pays_livraison_libelle,
    est_pays_origine_special,
    est_pays_livraison_special,
    COUNT(*) AS nb_livraisons,
    SUM(prix_commande) AS prix_total
FROM dw.v_livraisons_analyse
GROUP BY
    pays_origine_libelle,
    pays_livraison_libelle,
    est_pays_origine_special,
    est_pays_livraison_special
ORDER BY prix_total DESC
LIMIT 15;

-- 8. Special Country Codes Usage (Codes Outside 1..50: e.g., 0, 98, 99)
SELECT
    p.code_pays_source,
    p.libelle_pays,
    COUNT(*) FILTER (WHERE f.pays_origine_sk = p.pays_sk) AS livraisons_origine,
    COUNT(*) FILTER (WHERE f.pays_livraison_sk = p.pays_sk) AS livraisons_destination
FROM dw.dim_pays p
LEFT JOIN dw.fact_livraison f
    ON f.pays_origine_sk = p.pays_sk OR f.pays_livraison_sk = p.pays_sk
WHERE p.est_code_special
GROUP BY p.code_pays_source, p.libelle_pays
ORDER BY p.code_pays_source;

-- 9. Recent ETL Execution Audit History
SELECT
    run_id,
    started_at,
    duration_sec,
    source_files,
    raw_rows,
    parsed_rows,
    malformed_rows,
    accepted_rows,
    rejected_rows,
    loaded_rows,
    status
FROM dw.etl_run_log
ORDER BY run_id DESC
LIMIT 10;
