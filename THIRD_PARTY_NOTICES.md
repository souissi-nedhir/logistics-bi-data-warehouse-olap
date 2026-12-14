# Third-Party Notices & Data Provenance

This repository combines original BI engineering code (MIT-licensed, see [LICENSE](LICENSE)) with third-party open-source and proprietary community-licensed dependencies. Review the terms below before deploying or modifying this project.

---

## 1. OLAP Engine: Atoti Community Edition (`atoti == 6.2.4`)

- **Vendor / Licensor:** ActiveViam
- **License:** Atoti Community Edition End User License Agreement (EULA)
- **Terms & Scope:** This project uses `atoti` Community Edition strictly for **academic, educational, and non-commercial evaluation** (`ATOTI_HIDE_EULA_MESSAGE=True` is configured for local UI/CLI ergonomics and does **not** waive EULA restrictions).
- **Commercial Use:** Any commercial or production deployment of Atoti requires a separate commercial license from ActiveViam.
- **Bundled Java Runtime (`jdk4py`):** Used by Atoti's in-memory JVM OLAP server; governed by its respective OpenJDK / GPLv2 + Classpath Exception and Python packaging licenses.

---

## 2. Core Open-Source Dependencies

| Component | Version (Verified) | License (Upstream) | Role |
| :--- | :--- | :--- | :--- |
| PostgreSQL | 14+ (`postgres:14-alpine`) | PostgreSQL License | Star-schema Data Warehouse & analytical views |
| `pygrametl` | 2.9 | BSD-2-Clause | Dimensional & batch fact ETL framework |
| `psycopg2-binary` | 2.9.13 | LGPL-3.0 | PostgreSQL database adapter |
| `streamlit` | 1.68.0 | Apache-2.0 | Interactive BI web application |
| `plotly` | 7.2.0 | MIT | Interactive visualizations |
| `pandas` | 3.1.2 | BSD-3-Clause | Tabular manipulation & CSV/Excel export |
| `scikit-learn` | 1.9.1 | BSD-3-Clause | Chronological ML forecasting baseline (Ridge & Random Forest) |
| `openpyxl` | 3.1.5 | MIT | Excel (`.xlsx`) workbook export |
| `python-dotenv` | 1.2.4 | BSD-3-Clause | `.env` configuration loader |
| `pytest` | 9.2.0 | MIT | Automated unit & integration test runner |

---

## 3. Dataset Provenance & Redistribution Notice

- **Academic Dataset (`Projet3.csv` / `P3`):** Provided within the ISG Tunis *LE&BI* academic module (containing mock supplier records derived from Talend Data Integration sample exercises). Because no explicit public open-data redistribution license is attached to the course archive, `data/Projet3.csv` is **excluded from Git** via `.gitignore`.
- **Public Synthetic Demo Dataset (`data/sample_deliveries.csv`):** Generated deterministically by [`scripts/generate_sample_data.py`](scripts/generate_sample_data.py) using 100% synthetic supplier names, addresses, dates, durations, quantities, and order amounts. It preserves the exact 9-column `;`-delimited contract and quality-control edge cases (1 exact duplicate row, 1 invalid duration format, 1 empty row, 8 missing-year gaps, and special country codes `0, 98, 99`) so anyone can reproduce and test the full BI pipeline publicly.
