"""Unit and reconciliation tests for CSV extraction and validation."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import pytest

from config import DEFAULT_CSV_PATH
from tests.conftest import PROJET3_CSV_PATH, requires_projet3
from etl import (
    extract_and_validate_csv,
    parse_delivery_date,
    parse_delivery_duration,
    parse_exact_int,
    parse_positive_decimal,
    preview_csv,
)

HEADER = "id;NomFournisseur;AddressFournisseur;idPays;idPaysLivraison;DateLivraison;TempsLivraison;Qte;PrixCommande"


def test_malformed_csv_column_count(tmp_path: Path) -> None:
    bad_csv = tmp_path / "malformed.csv"
    bad_csv.write_text(
        "\n".join(
            [
                HEADER,
                "1;Supplier A;123 Rd;1;2;01/01/2000 10:00;10:00.0;100;200.5",
                "2;Broken Row;Only Four Cols;1",
            ]
        ),
        encoding="utf-8",
    )
    res = extract_and_validate_csv([bad_csv], rejected_dir=tmp_path / "rej")
    assert res.raw_rows == 2
    assert res.parsed_rows == 1
    assert res.malformed_rows == 1
    assert res.accepted_rows == 1
    assert res.rejected_rows == 0
    assert res.is_reconciled
    assert res.rejected_records[0].line_number == 3
    assert res.rejected_records[0].reason == "MALFORMED_COLUMN_COUNT:4"


def test_invalid_date_rejected(tmp_path: Path) -> None:
    csv_path = tmp_path / "bad_date.csv"
    csv_path.write_text(
        "\n".join(
            [
                HEADER,
                "1;Supplier A;123 Rd;1;2;31/02/2000 10:00;10:00.0;100;200.5",
            ]
        ),
        encoding="utf-8",
    )
    res = extract_and_validate_csv([csv_path], rejected_dir=tmp_path / "rej")
    assert res.accepted_rows == 0
    assert res.rejected_rows == 1
    assert res.rejected_records[0].line_number == 2
    assert res.rejected_records[0].reason.startswith("INVALID_DATE_FORMAT:")


def test_empty_and_null_rows_rejected(tmp_path: Path) -> None:
    csv_path = tmp_path / "nulls.csv"
    csv_path.write_text(
        "\n".join(
            [
                HEADER,
                ";;;;;;;;",
                "2;;123 Rd;1;2;01/01/2000 10:00;10:00.0;100;200.5",
            ]
        ),
        encoding="utf-8",
    )
    res = extract_and_validate_csv([csv_path], rejected_dir=tmp_path / "rej")
    assert res.parsed_rows == 2
    assert res.rejected_rows == 2
    assert res.rejected_records[0].reason == "EMPTY_ROW"
    assert res.rejected_records[1].reason == "MISSING_SUPPLIER_NAME"


def test_duration_validation_and_anomaly_flag() -> None:
    sec, flag = parse_delivery_duration("26:40.0")
    assert sec == Decimal("1600.0")
    assert flag is False

    # Above 1440 minutes -> accepted and flagged as anomaly, not rejected
    sec_high, flag_high = parse_delivery_duration("1441:05.5")
    assert sec_high == Decimal("86465.5")
    assert flag_high is True

    # Invalid timestamp-like duration and seconds >= 60 -> rejected
    for bad_val in ("2006-02-29 06:41:36.000", "10:60.0", "abc"):
        try:
            parse_delivery_duration(bad_val)
            raise AssertionError(f"Expected ValueError for {bad_val}")
        except ValueError:
            pass


def test_exact_int_and_decimal_precision() -> None:
    assert parse_exact_int("12.0") == 12
    assert parse_positive_decimal("400.8", max_scale=2, field_name="Qte") == Decimal("400.8")
    assert parse_positive_decimal("61521.4852", max_scale=4, field_name="PrixCommande") == Decimal("61521.4852")

    try:
        parse_exact_int("12.5")
        raise AssertionError("Non-integral ID must not be rounded")
    except ValueError as exc:
        assert "NON_INTEGRAL_ID" in str(exc)

    assert parse_delivery_date("03/11/2006 09:20").hour == 9


@pytest.mark.projet3
@requires_projet3
def test_real_projet3_reconciliation(tmp_path: Path) -> None:
    assert PROJET3_CSV_PATH is not None and PROJET3_CSV_PATH.exists(), "Projet3.csv must exist in workspace"
    preview = preview_csv(PROJET3_CSV_PATH, max_rows=10)
    assert preview["column_count"] == 9
    assert preview["raw_row_count"] == 5002
    assert len(preview["preview_df"]) == 10

    res = extract_and_validate_csv([PROJET3_CSV_PATH], rejected_dir=tmp_path / "rej")
    assert res.is_reconciled
    assert res.raw_rows == 5002
    assert res.parsed_rows == 5002
    assert res.malformed_rows == 0
    assert res.accepted_rows == 4999
    assert res.rejected_rows == 3

    reasons_by_line = {r.line_number: r.reason for r in res.rejected_records}
    assert reasons_by_line == {
        8: "EXACT_DUPLICATE_ROW",
        998: "INVALID_DELIVERY_DURATION_FORMAT:2006-02-29 06:41:36.000",
        3601: "EMPTY_ROW",
    }

    # Verify near-duplicates 4641..4650 are preserved
    accepted_ids = {r.source_id for r in res.accepted_records}
    for near_dup_id in range(4641, 4651):
        assert near_dup_id in accepted_ids

    # Verify exact decimal sums (5001 non-blank minus line 8 id=6 and line 998 id=996)
    assert sum(r.qte for r in res.accepted_records) == Decimal("251965159.60")
    assert sum(r.prix_commande for r in res.accepted_records) == Decimal("249427434.6743")
