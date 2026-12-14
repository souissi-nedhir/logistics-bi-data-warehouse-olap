# Technical Architecture & Engineering Decisions

This document provides a deep-dive technical reference for the **Logistics BI Data Warehouse & OLAP Platform** (`bi_projet3_dw`), complementing the high-level overview in [`README.md`](../README.md) and the French academic report in [`report/report.pdf`](../report/report.pdf).

---

## 1. Layered System Architecture

The codebase enforces a strict separation between configuration, database access, ETL processing, analytical transformations, OLAP cube serving, ML forecasting, and UI presentation (`app.py`):

| Layer | Module / File | Responsibilities |
| :--- | :--- | :--- |
| **Configuration** | [`config.py`](../config.py) | Loads `.env` parameters into an immutable `DBConfig` dataclass (`password` marked `repr=False`), resolves default CSV priority (`Projet3.csv` → `data/Projet3.csv` → `data/sample_deliveries.csv`), and scopes workspace CSV discovery safely. |
| **Database Layer** | [`db.py`](../db.py) | Manages `psycopg2` connections, sanitizes error messages to prevent credential leaks, provisions the target database (`ensure_database_exists`), executes the idempotent DDL (`init_dw_schema`), and fetches parameterized DataFrames. |
| **DDL & Views** | [`sql/create_dw.sql`](../sql/create_dw.sql) | Defines the `dw` schema, star tables (`dim_fournisseur`, `dim_pays`, `dim_temps`, `fact_livraison`), ETL audit log (`etl_run_log`), B-Tree indexes, and analytical views (`v_pays_origine`, `v_pays_livraison`, `v_livraisons_analyse`). |
| **Analytical SQL** | [`sql/analytical_queries.sql`](../sql/analytical_queries.sql) | Curated read-only verification queries (row counts, orphan-FK checks, KPI reconciliation, annual gap detection, top suppliers, and country corridors). |
| **ETL Pipeline** | [`etl.py`](../etl.py) | Performs BOM-safe UTF-8 CSV parsing, strict `Decimal` and `MM:SS.s` validation, mathematical reconciliation, rejection logging (`rejected/`), and transactional `pygrametl` loading. |
| **BI Dashboard** | [`dashboard.py`](../dashboard.py) | Queries `dw.v_livraisons_analyse`, normalizes PostgreSQL `Decimal`/`date` columns, applies 4-axis filters, computes 5 KPIs, and generates 3 Plotly chart families. |
| **OLAP Engine** | [`olap.py`](../olap.py) | Wraps `Atoti 6.2.4` (`OlapCubeManager`) in `mode="manual"` with 4 hierarchies, 4 measures, 5 OLAP operations (`Roll-up`, `Drill-down`, `Slice`, `Dice`, `Pivot`), and automatic JVM session recovery. |
| **ML Forecasting** | [`ml.py`](../ml.py) | Builds lag-based annual features (`annee`, `lag_1`, `lag_2`, `rolling_mean_3`, `prev_nb_livraisons`, `year_gap`), evaluates `Naive` vs. `Ridge` vs. `RandomForestRegressor` chronologically, and projects future years. |
| **Web Interface** | [`app.py`](../app.py) | 7-section Streamlit web application with `@st.cache_data` / `@st.cache_resource` cache invalidation, CSV/Excel exports, and 1-click full-pipeline automation. |

---

## 2. Dimensional Modeling & Design Trade-Offs

### Grain & Fact Table (`dw.fact_livraison`)
- **Grain:** 1 row = 1 validated delivery order uniquely identified by `source_id` (source column `id`).
- **Foreign Keys:** `fournisseur_sk`, `pays_origine_sk`, `pays_livraison_sk`, `temps_sk` (all indexed with B-Tree indexes).
- **Degenerate Attributes:** `heure_livraison` (`TIME`), `heure_jour` (`SMALLINT`), `adresse_fournisseur_source` (`VARCHAR(100)`), `temps_livraison_brut` (`VARCHAR(20)`).
- **Measures & Flags:**
  - `qte` (`NUMERIC(12, 2)`, additive, strictly `> 0`)
  - `prix_commande` (`NUMERIC(14, 4)`, additive order total, strictly `> 0`)
  - `temps_livraison_sec` (`NUMERIC(10, 1)`, non-additive duration in seconds — aggregated via `AVG`, `MIN`, `MAX`)
  - `flag_duree_anomalie` (`BOOLEAN`, `TRUE` when `minutes > 1440`; flagged rather than auto-rejected)

### Why SCD Type 2 Was Explicitly Rejected for `dw.dim_fournisseur`
Source profiling on `Projet3.csv` revealed that suppliers do not have slowly changing headquarters addresses: each of the 165 suppliers appears with **17 to 41 distinct addresses** and **13 to 33 distinct origin countries**, including multiple origin countries on the same calendar day (15 `(Fournisseur, Jour)` pairs). Because address and origin country represent per-shipment dispatch attributes (an N:M relationship) rather than longitudinal master-data history:
1. Every delivery's exact dispatch address is preserved verbatim in `dw.fact_livraison.adresse_fournisseur_source`.
2. `dw.dim_fournisseur.derniere_adresse_observee` stores only the chronologically latest observed address per supplier as a descriptive summary attribute.

### Role-Playing Country Dimension (`dw.dim_pays`)
- Both `pays_origine_sk` and `pays_livraison_sk` reference `dw.dim_pays`.
- Source numeric IDs are preserved verbatim as `Pays <id>` (never mapped to guessed country names), and codes outside `1..50` (`0`, `98`, `99`) are flagged via `est_code_special = TRUE`.
- Two SQL role views (`dw.v_pays_origine` and `dw.v_pays_livraison`) prevent column collisions in `dw.v_livraisons_analyse`.

---

## 3. ETL Validation, Reconciliation & Transactional Idempotency

`etl.py` enforces two strict accounting identities on every run:

$$\text{raw\_rows} = \text{parsed\_rows} + \text{malformed\_rows}$$
$$\text{parsed\_rows} = \text{accepted\_rows} + \text{rejected\_rows}$$

Key implementation guarantees:
- **Exact Numeric Parsing:** `parse_exact_int()` and `parse_positive_decimal()` use Python `Decimal` rather than floating-point parsing—rejecting non-integral IDs without silent rounding (`12.5` fails) and enforcing target column scale (`<= 2` for `Qte`, `<= 4` for `PrixCommande`).
- **Duration Validation:** `parse_delivery_duration()` requires `MM:SS.s` with `SS < 60` (e.g., rejecting timestamp strings such as `2006-02-29 06:41:36.000`).
- **Deduplication Rule:** Exact duplicate rows across all 9 columns (e.g., `Projet3.csv` line 8, `id=6`) are rejected as `EXACT_DUPLICATE_ROW`; conflicting IDs are rejected as `DUPLICATE_SOURCE_ID`; near-duplicate orders with distinct IDs are preserved.
- **`pygrametl 2.9` Python 3.12 Compatibility:** `CachedDimension(..., prefill=True)` uses custom 2-argument `idfinder(row, namemapping)` callbacks matching `pygrametl 2.9`'s `Dimension.insert()` call signature, paired with `BatchFactTable(batchsize=500)`.
- **Idempotency:** Inside a single PostgreSQL transaction, `dw.fact_livraison` is truncated (`TRUNCATE TABLE dw.fact_livraison RESTART IDENTITY`) while dimension surrogate keys are reused via `CachedDimension.ensure()`. Before `commit()`, `etl.py` verifies `loaded_rows == accepted_rows` and asserts `0` orphan foreign keys; any exception triggers full rollback and logs `status = 'FAILED'` to `dw.etl_run_log`.

---

## 4. OLAP Cube Engine (`Atoti 6.2.4`) & Session Resilience

- **Why `Atoti` over `cubes`:** The legacy Python `cubes` library is unmaintained and incompatible with Python 3.12 (`distutils`/`imp` removal). `Atoti 6.2.4` runs on Python 3.12 with an embedded `jdk4py` OpenJDK runtime.
- **Explicit Manual Hierarchies (`mode="manual"`):**
  - `Temps`: `annee` → `trimestre_libelle` → `mois`
  - `Pays_Origine`: `pays_origine_libelle`
  - `Pays_Livraison`: `pays_livraison_libelle`
  - `Fournisseur`: `nom_fournisseur`
- **Measures:** `Nb_Livraisons` (`count_distinct(livraison_sk)`), `Qte_Totale` (`sum(qte)`), `Prix_Total` (`sum(prix_commande)`), `Duree_Moyenne_Sec` (`mean(temps_livraison_sec)`).
- **Dynamic Port Allocation & Auto-Recovery:** `_find_free_port()` allocates an ephemeral localhost Py4J port so cube rebuilds never collide on stale sockets. Before every OLAP query (`rollup`, `drilldown`, `slice_cube`, `dice_cube`, `pivot_cube`), `_execute_with_retry()` checks `is_alive()` and transparently closes/rebuilds the session from PostgreSQL if the JVM session dropped.

---

## 5. Analytical Honesty & Chronological ML Protocol

- **Missing-Year Gaps:** In `dashboard.py`, `build_trend_line_chart(..., granularity="Année")` merges observed years onto a contiguous `[min_year..max_year]` sequence and preserves missing years as `None` with `connectgaps=False`, preventing false zero-interpolation.
- **Leak-Free ML Forecasting (`ml.py`):**
  - Aggregates strictly by observed year (`prepare_annual_features`) with lag-only features (`lag_1`, `lag_2`, `rolling_mean_3`, `prev_nb_livraisons`, `year_gap`).
  - Splits chronologically (~80% earliest years train, ~20% latest years test; `max(train_years) < min(test_years)`), never randomly shuffled.
  - Compares `Ridge` and shallow `RandomForestRegressor` (`max_depth=4`, `min_samples_leaf=2`) directly against a `Naive` (`t-1`) persistence baseline using `MAE`, `RMSE`, and `MAPE (%)`.
