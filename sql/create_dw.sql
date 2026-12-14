-- ============================================================================
-- Data Warehouse Schema: Projet3 (Suppliers & Logistics Deliveries)
-- Database: bi_projet3_dw | Schema: dw
-- Idempotent creation script (never drops existing databases or schemas)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS dw;

-- ----------------------------------------------------------------------------
-- 1. Dimension: Supplier (165 distinct suppliers)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.dim_fournisseur (
    fournisseur_sk            INTEGER PRIMARY KEY,
    nom_fournisseur           VARCHAR(100) NOT NULL UNIQUE,
    derniere_adresse_observee VARCHAR(100) NOT NULL
);

COMMENT ON TABLE dw.dim_fournisseur IS
    'Supplier dimension (one row per distinct NomFournisseur).';
COMMENT ON COLUMN dw.dim_fournisseur.derniere_adresse_observee IS
    'Latest observed address only (by DateLivraison). Supplier addresses vary per delivery in Projet3.csv and every per-delivery address is preserved on dw.fact_livraison.adresse_fournisseur_source.';

-- ----------------------------------------------------------------------------
-- 2. Dimension: Country (role-playing dimension: origin & delivery countries)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.dim_pays (
    pays_sk          INTEGER PRIMARY KEY,
    code_pays_source INTEGER NOT NULL UNIQUE,
    libelle_pays     VARCHAR(30) NOT NULL,
    est_code_special BOOLEAN NOT NULL DEFAULT FALSE
);

COMMENT ON TABLE dw.dim_pays IS
    'Role-playing country dimension preserving numeric source IDs without inventing country names.';
COMMENT ON COLUMN dw.dim_pays.libelle_pays IS
    'Display label formatted as "Pays <id>" (e.g., Pays 99).';
COMMENT ON COLUMN dw.dim_pays.est_code_special IS
    'TRUE for source codes outside 1..50 (0, 98, 99).';

-- ----------------------------------------------------------------------------
-- 3. Dimension: Time (Calendar Day grain; time-of-day retained on fact table)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.dim_temps (
    temps_sk          INTEGER PRIMARY KEY,
    date_complete     DATE NOT NULL UNIQUE,
    annee             SMALLINT NOT NULL,
    trimestre         SMALLINT NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    trimestre_libelle VARCHAR(10) NOT NULL,
    mois              SMALLINT NOT NULL CHECK (mois BETWEEN 1 AND 12),
    mois_libelle      VARCHAR(15) NOT NULL,
    jour              SMALLINT NOT NULL CHECK (jour BETWEEN 1 AND 31),
    jour_libelle      VARCHAR(12) NOT NULL,
    jour_semaine      VARCHAR(15) NOT NULL
);

COMMENT ON TABLE dw.dim_temps IS
    'Calendar time dimension at Day grain (hierarchy: Annee -> Trimestre -> Mois -> Jour).';
COMMENT ON COLUMN dw.dim_temps.temps_sk IS
    'Smart surrogate key formatted as YYYYMMDD integer.';

-- ----------------------------------------------------------------------------
-- 4. Fact Table: Logistics Deliveries
--    Grain: 1 row = 1 validated delivery order identified by source_id (id)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.fact_livraison (
    livraison_sk               BIGSERIAL PRIMARY KEY,
    source_id                  INTEGER NOT NULL UNIQUE,
    fournisseur_sk             INTEGER NOT NULL REFERENCES dw.dim_fournisseur(fournisseur_sk),
    pays_origine_sk            INTEGER NOT NULL REFERENCES dw.dim_pays(pays_sk),
    pays_livraison_sk          INTEGER NOT NULL REFERENCES dw.dim_pays(pays_sk),
    temps_sk                   INTEGER NOT NULL REFERENCES dw.dim_temps(temps_sk),
    heure_livraison            TIME NOT NULL,
    heure_jour                 SMALLINT NOT NULL CHECK (heure_jour BETWEEN 0 AND 23),
    adresse_fournisseur_source VARCHAR(100) NOT NULL,
    temps_livraison_brut       VARCHAR(20) NOT NULL,
    temps_livraison_sec        NUMERIC(10, 1) NOT NULL CHECK (temps_livraison_sec >= 0),
    flag_duree_anomalie        BOOLEAN NOT NULL DEFAULT FALSE,
    qte                        NUMERIC(12, 2) NOT NULL CHECK (qte > 0),
    prix_commande              NUMERIC(14, 4) NOT NULL CHECK (prix_commande > 0)
);

COMMENT ON TABLE dw.fact_livraison IS
    'Fact table at delivery-order grain (one row per validated delivery order source_id).';
COMMENT ON COLUMN dw.fact_livraison.adresse_fournisseur_source IS
    'Per-delivery supplier dispatch address preserved verbatim from CSV.';
COMMENT ON COLUMN dw.fact_livraison.temps_livraison_sec IS
    'Non-additive delivery duration converted to seconds from MM:SS.s (use AVG/MIN/MAX).';
COMMENT ON COLUMN dw.fact_livraison.flag_duree_anomalie IS
    'TRUE when delivery duration exceeds 1440 minutes (flagged, not auto-rejected).';
COMMENT ON COLUMN dw.fact_livraison.qte IS
    'Additive order quantity (unit unknown in source documentation).';
COMMENT ON COLUMN dw.fact_livraison.prix_commande IS
    'Additive order monetary amount (currency unknown in source documentation).';

CREATE INDEX IF NOT EXISTS idx_fact_livraison_temps
    ON dw.fact_livraison (temps_sk);
CREATE INDEX IF NOT EXISTS idx_fact_livraison_fournisseur
    ON dw.fact_livraison (fournisseur_sk);
CREATE INDEX IF NOT EXISTS idx_fact_livraison_pays_origine
    ON dw.fact_livraison (pays_origine_sk);
CREATE INDEX IF NOT EXISTS idx_fact_livraison_pays_livraison
    ON dw.fact_livraison (pays_livraison_sk);

-- ----------------------------------------------------------------------------
-- 5. Operational Table: ETL Execution Log (History Bonus)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dw.etl_run_log (
    run_id         SERIAL PRIMARY KEY,
    started_at     TIMESTAMPTZ NOT NULL,
    finished_at    TIMESTAMPTZ NOT NULL,
    duration_sec   NUMERIC(10, 3) NOT NULL,
    source_files   TEXT NOT NULL,
    raw_rows       INTEGER NOT NULL,
    parsed_rows    INTEGER NOT NULL,
    malformed_rows INTEGER NOT NULL,
    accepted_rows  INTEGER NOT NULL,
    rejected_rows  INTEGER NOT NULL,
    loaded_rows    INTEGER NOT NULL,
    status         VARCHAR(20) NOT NULL,
    error_message  TEXT
);

-- ----------------------------------------------------------------------------
-- 6. Role-Playing & Analytical Views ("intégrant les vues exprimées")
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW dw.v_pays_origine AS
SELECT
    pays_sk          AS pays_origine_sk,
    code_pays_source AS code_pays_origine,
    libelle_pays     AS pays_origine_libelle,
    est_code_special AS est_pays_origine_special
FROM dw.dim_pays;

CREATE OR REPLACE VIEW dw.v_pays_livraison AS
SELECT
    pays_sk          AS pays_livraison_sk,
    code_pays_source AS code_pays_livraison,
    libelle_pays     AS pays_livraison_libelle,
    est_code_special AS est_pays_livraison_special
FROM dw.dim_pays;

CREATE OR REPLACE VIEW dw.v_livraisons_analyse AS
SELECT
    f.livraison_sk,
    f.source_id,
    f.temps_sk,
    t.date_complete,
    t.annee,
    t.trimestre,
    t.trimestre_libelle,
    t.mois,
    t.mois_libelle,
    t.jour,
    t.jour_libelle,
    t.jour_semaine,
    f.heure_livraison,
    f.heure_jour,
    f.fournisseur_sk,
    sup.nom_fournisseur,
    sup.derniere_adresse_observee,
    f.adresse_fournisseur_source,
    po.pays_origine_sk,
    po.code_pays_origine,
    po.pays_origine_libelle,
    po.est_pays_origine_special,
    pl.pays_livraison_sk,
    pl.code_pays_livraison,
    pl.pays_livraison_libelle,
    pl.est_pays_livraison_special,
    f.temps_livraison_brut,
    f.temps_livraison_sec,
    f.flag_duree_anomalie,
    f.qte,
    f.prix_commande
FROM dw.fact_livraison f
JOIN dw.dim_fournisseur sup ON f.fournisseur_sk = sup.fournisseur_sk
JOIN dw.dim_temps t         ON f.temps_sk = t.temps_sk
JOIN dw.v_pays_origine po   ON f.pays_origine_sk = po.pays_origine_sk
JOIN dw.v_pays_livraison pl ON f.pays_livraison_sk = pl.pays_livraison_sk;
