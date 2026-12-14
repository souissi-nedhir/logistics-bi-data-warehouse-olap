# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""Generate a deterministic, 100% synthetic logistics CSV dataset for public reproduction.

The generated dataset (`data/sample_deliveries.csv`) mimics the exact schema,
edge cases, missing-year gaps, and reconciliation properties of the academic P3
specification without redistributing any external course files.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import random

EXPECTED_HEADER = [
    "id",
    "NomFournisseur",
    "AddressFournisseur",
    "idPays",
    "idPaysLivraison",
    "DateLivraison",
    "TempsLivraison",
    "Qte",
    "PrixCommande",
]

MISSING_YEARS = {1973, 1976, 1979, 1981, 1984, 1988, 1991, 1995}
OBSERVED_YEARS = [y for y in range(1970, 2008) if y not in MISSING_YEARS]

SYNTHETIC_SUPPLIERS = [f"Fournisseur_Demo_{idx:02d}" for idx in range(1, 26)]
SYNTHETIC_ADDRESSES = [f"{100 + idx * 7} Avenue Logistique Secteur {(idx % 5) + 1}" for idx in range(1, 41)]
ORIGIN_COUNTRY_CODES = [*range(1, 21), 0, 98, 99]
DEST_COUNTRY_CODES = [*range(1, 21), 99]


def generate_sample_csv(output_path: Path, n_valid: int = 600, seed: int = 42) -> dict[str, int]:
    """Write a deterministic synthetic CSV with exactly 3 controlled QC rejections."""
    rng = random.Random(seed)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    rows: list[list[str]] = []
    for idx in range(1, n_valid + 1):
        # Guarantee every one of the 30 observed years has >= 12 deliveries
        year = OBSERVED_YEARS[(idx - 1) % len(OBSERVED_YEARS)]
        base_date = datetime(year, 1, 1)
        day_offset = rng.randint(0, 364)
        dt = base_date + timedelta(days=day_offset, hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
        if dt.year != year:
            dt = datetime(year, 12, 28, dt.hour, dt.minute)

        supplier = SYNTHETIC_SUPPLIERS[(idx - 1) % len(SYNTHETIC_SUPPLIERS)]
        address = rng.choice(SYNTHETIC_ADDRESSES)

        if idx == 1:
            orig_country, dest_country = 99, 99
        elif idx == 2:
            orig_country, dest_country = 98, 5
        elif idx == 4:
            orig_country, dest_country = 0, 12
        else:
            orig_country = rng.choice(ORIGIN_COUNTRY_CODES[:20])
            dest_country = rng.choice(DEST_COUNTRY_CODES[:20])

        # Include one > 1440-minute duration anomaly on id=50 to exercise flag_duree_anomalie
        if idx == 50:
            dur_str = "1465:12.5"
        else:
            mins = rng.randint(0, 54)
            secs = rng.randint(0, 59)
            tenths = rng.choice([0, 2, 5, 8])
            dur_str = f"{mins:02d}:{secs:02d}.{tenths}"

        # Mix integer and 2-decimal quantities, and 4-decimal prices
        if idx % 7 == 0:
            qte_val = Decimal(rng.randint(100, 50000)) + Decimal(rng.randint(1, 99)) / Decimal(100)
            qte_str = f"{qte_val:.2f}"
        else:
            qte_str = str(rng.randint(100, 95000))

        prix_val = Decimal(rng.randint(50, 95000)) + Decimal(rng.randint(1, 9999)) / Decimal(10000)
        prix_str = f"{prix_val:.4f}"

        rows.append(
            [
                str(idx),
                supplier,
                address,
                str(orig_country),
                str(dest_country),
                dt.strftime("%d/%m/%Y %H:%M"),
                dur_str,
                qte_str,
                prix_str,
            ]
        )

    # Inject 3 controlled quality-control rejections:
    # 1. Line 8 (0-based data index 6 after line 7 index 5): exact duplicate of id=6
    dup_row = list(rows[5])
    rows.insert(6, dup_row)

    # 2. Line 120: invalid timestamp-like TempsLivraison (uses a unique id=9001)
    rows.insert(
        118,
        [
            "9001",
            SYNTHETIC_SUPPLIERS[0],
            SYNTHETIC_ADDRESSES[0],
            "10",
            "12",
            "15/06/2003 08:30",
            "2006-02-29 06:41:36.000",
            "12500",
            "45120.2500",
        ],
    )

    # 3. Line 250: completely empty row (9 empty semicolon-separated columns)
    rows.insert(248, ["", "", "", "", "", "", "", "", ""])

    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(EXPECTED_HEADER)
        writer.writerows(rows)

    return {
        "raw_rows": len(rows),
        "accepted_rows": n_valid,
        "rejected_rows": 3,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic logistics sample dataset.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "sample_deliveries.csv",
        help="Destination CSV path.",
    )
    parser.add_argument("--rows", type=int, default=600, help="Number of valid synthetic deliveries.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    args = parser.parse_args()

    stats = generate_sample_csv(args.output, n_valid=args.rows, seed=args.seed)
    print(
        f"Generated {args.output}: {stats['raw_rows']} raw rows "
        f"({stats['accepted_rows']} valid + {stats['rejected_rows']} QC rejections)."
    )


if __name__ == "__main__":
    main()
