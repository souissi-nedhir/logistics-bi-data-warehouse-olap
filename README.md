# Logistics Data Warehouse, PygramETL Pipeline & Atoti OLAP Platform

> **Academic Title:** *Conception, Alimentation ETL et Exploitation OLAP d'un Entrepôt de Données Logistiques*  
> **Authors:** Nedhir Souissi & Dhia Khemiri — 3 BI2 (*3ème LNBI*), Institut Supérieur de Gestion de Tunis (ISG Tunis)  
> **Module:** Langages de programmation évolués – BI (LE&BI) | **Academic Year:** 2026–2027 | **Faculty:** Zahra Kodia & Kamel Khemissi

[![CI](https://github.com/souissi-nedhir/logistics-bi-data-warehouse-olap/actions/workflows/ci.yml/badge.svg)](https://github.com/souissi-nedhir/logistics-bi-data-warehouse-olap/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![PostgreSQL 14+](https://img.shields.io/badge/PostgreSQL-14%2B-336791?logo=postgresql&logoColor=white)
![PygramETL 2.9](https://img.shields.io/badge/ETL-pygrametl%202.9-0f766e)
![Atoti 6.2.4](https://img.shields.io/badge/OLAP-Atoti%206.2.4%20Community-6d28d9)
![Streamlit](https://img.shields.io/badge/UI-Streamlit%20%2B%20Plotly-FF4B4B?logo=streamlit&logoColor=white)
![Code License: MIT](https://img.shields.io/badge/Code%20License-MIT-green.svg)

An end-to-end **Business Intelligence & Decision-Support System** built around a PostgreSQL Star Schema (`bi_projet3_dw`), a reconciled `pygrametl` ETL pipeline, an interactive Streamlit & Plotly analytical dashboard, a multidimensional **Atoti** OLAP cube (`Roll-up`, `Drill-down`, `Slice`, `Dice`, `Pivot`), and an exploratory chronological Machine Learning forecasting module.

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Star Schema Data Warehouse](#star-schema-data-warehouse)
- [Key Engineering Highlights](#key-engineering-highlights)
- [Application Showcase](#application-showcase)
- [Quick Start & Reproducibility](#quick-start--reproducibility)
- [Running Automated Tests](#running-automated-tests)
- [Project Structure](#project-structure)
- [Academic Benchmarks & Dataset Policy](#academic-benchmarks--dataset-policy)
- [Licensing & Atoti Community Notice](#licensing--atoti-community-notice)

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Sources["1. CSV Data Sources"]
        CSV["CSV Inputs (; delimited)<br/>data/sample_deliveries.csv or local Projet3.csv"]
    end

    subgraph ETL["2. Validation & PygramETL Pipeline (etl.py)"]
        QC["Strict Parsing, Decimal Scale & Duplicate QC"]
        REJ["Rejection Audit CSV<br/>(rejected/rejected_records_latest.csv)"]
        LOAD["pygrametl CachedDimension + BatchFactTable<br/>(Single Transaction + FK Verification)"]
        CSV --> QC
        QC --> REJ
        QC --> LOAD
    end

    subgraph DW["3. PostgreSQL Star Schema (sql/create_dw.sql)"]
        DIMS["dw.dim_fournisseur | dw.dim_pays | dw.dim_temps"]
        FACT["dw.fact_livraison + dw.etl_run_log"]
        VIEW["dw.v_livraisons_analyse<br/>(with v_pays_origine & v_pays_livraison)"]
        LOAD --> DIMS
        LOAD --> FACT
        DIMS --> VIEW
        FACT --> VIEW
    end

    subgraph BI["4. Analytical & Decision Layer (app.py)"]
        DASH["Plotly Dashboard (dashboard.py)<br/>4 Filters • 5 KPIs • 3 Chart Families"]
        OLAP["Atoti 6.2.4 OLAP Cube (olap.py)<br/>Roll-up • Drill-down • Slice • Dice • Pivot"]
        ML["Chronological ML (ml.py)<br/>Naive vs. Ridge vs. Random Forest"]
        VIEW --> DASH
        VIEW --> OLAP
        VIEW --> ML
    end
```

For a deep dive into design trade-offs, session recovery, and SQL views, see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the full French technical report in [`report/report.pdf`](report/report.pdf).

---

## Star Schema Data Warehouse

The PostgreSQL schema (`dw` inside database `bi_projet3_dw`, defined in [`sql/create_dw.sql`](sql/create_dw.sql)) models logistics deliveries at **1 row per validated delivery order (`source_id`)**:

![Star Schema of the Logistics Data Warehouse (dw)](report/assets/star_schema.svg)

| Object | Type | Purpose & Modeling Notes |
| :--- | :--- | :--- |
| `dw.fact_livraison` | Fact Table | Stores `source_id`, 4 indexed foreign keys, degenerate shipment attributes (`heure_livraison`, `heure_jour`, `adresse_fournisseur_source`, `temps_livraison_brut`), measures (`qte` `NUMERIC(12,2)`, `prix_commande` `NUMERIC(14,4)`, `temps_livraison_sec` `NUMERIC(10,1)`), and `flag_duree_anomalie`. |
| `dw.dim_fournisseur` | Dimension | Distinct suppliers (`nom_fournisseur`) plus `derniere_adresse_observee` (latest chronological address only; per-delivery addresses remain on the fact table). |
| `dw.dim_pays` | Role-Playing Dim | Preserves numeric country IDs verbatim as `Pays <id>` without guessing geography; flags codes outside `1..50` (`0, 98, 99`) via `est_code_special`. Exposed via `dw.v_pays_origine` and `dw.v_pays_livraison`. |
| `dw.dim_temps` | Dimension | Calendar day grain (`temps_sk` = `YYYYMMDD` integer) with French hierarchy labels (`annee` → `trimestre_libelle` → `mois_libelle` → `jour_libelle`). |
| `dw.etl_run_log` | Audit Table | Logs start/end timestamps, duration, source files, reconciliation counters, status (`SUCCESS`/`FAILED`), and error message per ETL run. |
| `dw.v_livraisons_analyse` | Analytical View | Denormalized star join consumed uniformly by `dashboard.py`, `olap.py`, and `ml.py`. |

---

## Key Engineering Highlights

1. **Mathematical ETL Reconciliation & Idempotency (`etl.py`):**
   - Every run enforces `raw_rows == parsed_rows + malformed_rows` and `parsed_rows == accepted_rows + rejected_rows`.
   - Exact `Decimal` parsing avoids floating-point rounding on IDs, quantities (`<= 2` decimals), and order prices (`<= 4` decimals); `MM:SS.s` validation rejects malformed timestamps (`SS >= 60` or non-matching strings) while flagging durations `> 1440` min instead of dropping valid outliers.
   - Repeated ETL runs truncate `dw.fact_livraison` inside a single PostgreSQL transaction, reuse dimension surrogate keys via `pygrametl.CachedDimension.ensure()`, verify `0` orphan foreign keys before commit, and log rejections to `rejected/rejected_records_latest.csv`.
2. **Analytical Transparency (`dashboard.py`):**
   - Missing calendar years in time series are joined onto a continuous year range and explicitly plotted as `None` with `connectgaps=False`—showing visible breaks rather than fabricating zero-volume years.
   - Units for `Qte` and `PrixCommande` are never invented (`(unité source)`), and numeric country IDs remain `Pays <id>`.
3. **Self-Healing Atoti OLAP Cube (`olap.py`):**
   - Built in `mode="manual"` with explicit hierarchies (`Temps`, `Pays_Origine`, `Pays_Livraison`, `Fournisseur`) and 4 measures (`Nb_Livraisons`, `Qte_Totale`, `Prix_Total`, `Duree_Moyenne_Sec`).
   - Allocates dynamic Py4J localhost ports and automatically detects and rebuilds dropped JVM sessions before retrying OLAP queries, verified against PostgreSQL `GROUP BY` ground truth in [`tests/test_olap.py`](tests/test_olap.py).
4. **Leak-Free Chronological ML Forecasting (`ml.py`):**
   - Uses strict chronological train/test splits (never random shuffling) with lagged annual features only, benchmarking regularized `Ridge` and shallow `RandomForestRegressor` against a `Naive (t-1)` persistence baseline.
5. **Credential Safety (`config.py`, `db.py`):**
   - Passwords are excluded from dataclass `repr`, masked in Streamlit inputs, omitted from sanitized PostgreSQL connection errors (verified by unit/integration tests), and ignored via `.gitignore`.

---

## Application Showcase

All 7 sections run inside the Streamlit web application ([`app.py`](app.py)) with clean separation from business logic:

<details open>
<summary><strong>1–3. PostgreSQL Setup, CSV Preview & Reconciled PygramETL Pipeline</strong></summary>

| 1. PostgreSQL Config & DW Health | 2. CSV Source Selection & Preview | 3. PygramETL Execution & Rejections |
| :---: | :---: | :---: |
| ![PostgreSQL Configuration](report/assets/screenshots/01_config_postgresql.png) | ![CSV Sources Preview](report/assets/screenshots/02_sources_donnees.png) | ![PygramETL Reconciliation](report/assets/screenshots/03_etl_pygrametl.png) |

</details>

<details open>
<summary><strong>4–7. Plotly Dashboard, Atoti OLAP Cube, 1-Click Automation & ML Forecasting</strong></summary>

| 4. Analytical Dashboard (KPIs & 3 Charts) | 5. Atoti Multidimensional OLAP Cube |
| :---: | :---: |
| ![Analytical Dashboard](report/assets/screenshots/04_dashboard.png) | ![Atoti OLAP Cube](report/assets/screenshots/05_olap_atoti.png) |

| 6. One-Click Full BI Pipeline | 7. Chronological ML Forecasting (Bonus) |
| :---: | :---: |
| ![Full Pipeline Automation](report/assets/screenshots/06_automatisation.png) | ![ML Forecasting](report/assets/screenshots/07_ml_prevision.png) |

</details>

---

## Quick Start & Reproducibility

### Prerequisites

- **Python 3.12** (`atoti 6.2.4` and `pygrametl 2.9` require Python 3.12; `atoti` bundles `jdk4py` so no manual Java installation is needed)
- **PostgreSQL 14+** (either local service or Docker via [`docker-compose.yml`](docker-compose.yml))

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/souissi-nedhir/logistics-bi-data-warehouse-olap.git
cd logistics-bi-data-warehouse-olap
```

Using `uv` (recommended):
```bash
uv venv --python 3.12 .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

uv pip install -r requirements.txt
```

Or with standard `python3.12 -m venv` + `pip`:
```bash
python3.12 -m venv .venv
# Activate .venv, then:
pip install -r requirements.txt
```

*(The exact Windows Python 3.12 environment freeze is preserved in [`requirements-lock.txt`](requirements-lock.txt).)*

### 2. Start PostgreSQL & Configure `.env`

Copy the environment template:
```bash
cp .env.example .env
```

Option A — **Spin up an isolated PostgreSQL 14 container** (matches `.env.example` defaults `PGUSER=postgres`, `PGPASSWORD=postgres`, `PGPORT=5432`):
```bash
docker compose up -d
```

Option B — **Use an existing local PostgreSQL 14+ instance** and update `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` in `.env`.

### 3. Launch the Streamlit Platform

```bash
streamlit run app.py
```

Open `http://localhost:8501` in your browser:
1. **Configuration PostgreSQL**: Test connection and click **Créer / Initialiser la base et le schéma DW** (`bi_projet3_dw` / `dw`).
2. **Sources de données**: Select [`data/sample_deliveries.csv`](data/sample_deliveries.csv) (automatically selected if `Projet3.csv` is not present locally) or upload any compatible `;`-delimited CSV.
3. **Automatisation complète** (or step-by-step via Section 3): Click **Exécuter tout le processus** to initialize the DW, load `pygrametl`, refresh the analytical view, and build the Atoti OLAP cube.

You can also run the curated verification queries in [`sql/analytical_queries.sql`](sql/analytical_queries.sql) directly against PostgreSQL.

---

## Running Automated Tests

The test suite uses `pytest` markers configured in [`pyproject.toml`](pyproject.toml):

```bash
# 1. Run offline unit & syntax tests (no PostgreSQL or JVM required)
pytest -v -m "not integration"

# 2. Run the full suite (PostgreSQL + PygramETL + Dashboard + Atoti OLAP + ML)
pytest -v
```

| Test File | Scope |
| :--- | :--- |
| [`tests/test_validation.py`](tests/test_validation.py) | CSV parsing, malformed rows, invalid dates, empty rows, `MM:SS.s` duration anomalies, `Decimal` precision, and `Projet3.csv` reconciliation (when present locally). |
| [`tests/test_sample_pipeline.py`](tests/test_sample_pipeline.py) | Deterministic synthetic sample generator + full ETL, Dashboard KPIs/charts, Atoti OLAP vs. SQL cross-check, and chronological ML verification against `data/sample_deliveries.csv`. |
| [`tests/test_etl_dw.py`](tests/test_etl_dw.py) | Password-leak protection (`DBConfig`/error sanitizer) and `Projet3.csv` idempotent DW integration test. |
| [`tests/test_dashboard.py`](tests/test_dashboard.py) | Analytical view loading, 4-dimension filtering, KPIs, and missing-year gap verification (`connectgaps=False`). |
| [`tests/test_olap.py`](tests/test_olap.py) | Atoti `Roll-up`, `Drill-down`, `Slice`, `Dice`, and `Pivot` accuracy against PostgreSQL SQL (`< 1e-2`) plus closed-session JVM auto-recovery stress tests. |
| [`tests/test_ml.py`](tests/test_ml.py) | Strict chronological split (`train_years < test_years`), metrics, and horizon projections. |
| [`tests/test_pipeline.py`](tests/test_pipeline.py) | `app.py` AST syntax & Streamlit deprecation guard + end-to-end pipeline verification. |

---

## Project Structure

```text
├── .github/workflows/ci.yml        # GitHub Actions CI (Python 3.12 + PostgreSQL 14 service)
├── app.py                          # Streamlit 7-section web UI (presentation layer only)
├── config.py                       # .env loader, masked DBConfig, safe CSV path resolution
├── db.py                           # Safe psycopg2 connection, schema init, parameterized queries
├── etl.py                          # CSV validation, reconciliation, rejection log & pygrametl loader
├── dashboard.py                    # dw.v_livraisons_analyse queries, KPIs & 3 Plotly charts
├── olap.py                         # Atoti 6.2.4 cube manager with self-healing JVM recovery
├── ml.py                           # Chronological forecasting (Naive, Ridge, Random Forest)
├── sql/
│   ├── create_dw.sql               # Idempotent PostgreSQL Star Schema DDL, indexes & views
│   └── analytical_queries.sql      # Curated SQL verification & analytical queries
├── scripts/
│   └── generate_sample_data.py     # Deterministic generator for synthetic demo CSV
├── data/
│   └── sample_deliveries.csv       # 100% synthetic demo dataset (603 rows = 600 valid + 3 QC errors)
├── tests/                          # Unit, sample E2E, SQL-vs-OLAP, ML & pipeline pytest suites
├── docs/
│   └── ARCHITECTURE.md             # Deep-dive architecture & modeling rationale
├── report/
│   ├── report.md                   # Academic report source (French, Pandoc + Typst)
│   ├── report.pdf                  # Compiled 18-page academic technical report
│   └── assets/                     # Synchronized star_schema.svg & 7 real UI screenshots
├── docker-compose.yml              # Reproducible PostgreSQL 14-alpine container setup
├── pyproject.toml                  # Project metadata & pytest marker configuration
├── requirements.txt                # Direct cross-platform dependencies (Python 3.12)
├── requirements-lock.txt           # Exact Windows Python 3.12 lockfile snapshot
├── .env.example                    # Safe PostgreSQL & Atoti environment template
├── LICENSE                         # MIT License (original source code only)
└── THIRD_PARTY_NOTICES.md          # Atoti Community EULA & dependency licensing notices
```

---

## Academic Benchmarks & Dataset Policy

### Why `Projet3.csv` Is Excluded from Git
The original academic course file (`Projet3.csv` / `P3`, 5,002 raw rows) contains mock supplier names derived from Talend tutorial examples without an explicit open-data redistribution license. Out of respect for data redistribution boundaries, `Projet3.csv` is excluded via `.gitignore` and replaced in the public repository by [`data/sample_deliveries.csv`](data/sample_deliveries.csv) (`603` raw rows = `600` accepted + `3` controlled QC rejections, covering 30 observed years with 8 missing-year gaps and special country codes `0, 98, 99`).

If you have a local copy of `Projet3.csv` placed at the repository root or `data/Projet3.csv`, [`config.py`](config.py) detects it automatically and reproduces the verified academic benchmarks documented in [`report/report.pdf`](report/report.pdf):
- **Reconciliation:** `5,002` raw = `5,002` parsed + `0` malformed; `5,002` parsed = `4,999` accepted + `3` rejected (line 8 `EXACT_DUPLICATE_ROW`, line 998 invalid duration `2006-02-29 06:41:36.000`, line 3601 `EMPTY_ROW`).
- **Star Schema Counts:** `4,999` facts, `165` suppliers, `53` countries, `3,847` dates (`0` orphan FKs).
- **Exact Warehouse Totals:** `SUM(qte) = 251,965,159.60`, `SUM(prix_commande) = 249,427,434.6743`.

---

## Licensing & Atoti Community Notice

- **Original Code:** Released under the **MIT License** ([`LICENSE`](LICENSE)).
- **Atoti OLAP Engine (`atoti 6.2.4`):** Used strictly under the **Atoti Community Edition EULA** for academic, educational, and non-commercial evaluation. Commercial usage requires an ActiveViam commercial license. See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for full details.
