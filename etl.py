# Projet LE&BI - Souissi / Khemiri - 3 BI2
"""CSV validation, data reconciliation, and pygrametl Data Warehouse loader."""

from __future__ import annotations

import csv
import io
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
import psycopg2
import pygrametl
from pygrametl.tables import BatchFactTable, CachedDimension

from config import DBConfig, REJECTED_DIR

EXPECTED_COLUMNS = [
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

DURATION_PATTERN = re.compile(r"^(\d+):(\d{2})(?:\.(\d+))?$")
MAX_NORMAL_DURATION_MINUTES = 1440

FRENCH_MONTHS = {
    1: "Janvier",
    2: "Février",
    3: "Mars",
    4: "Avril",
    5: "Mai",
    6: "Juin",
    7: "Juillet",
    8: "Août",
    9: "Septembre",
    10: "Octobre",
    11: "Novembre",
    12: "Décembre",
}

FRENCH_WEEKDAYS = {
    0: "Lundi",
    1: "Mardi",
    2: "Mercredi",
    3: "Jeudi",
    4: "Vendredi",
    5: "Samedi",
    6: "Dimanche",
}


@dataclass(frozen=True)
class RejectedRecord:
    """Single rejected or malformed source line with exact provenance."""

    source_file: str
    line_number: int
    reason: str
    raw_record: str


@dataclass(frozen=True)
class ValidatedRecord:
    """Validated and typed delivery order ready for pygrametl loading."""

    source_id: int
    nom_fournisseur: str
    adresse_fournisseur_source: str
    code_pays_origine: int
    code_pays_livraison: int
    date_livraison: datetime
    temps_livraison_brut: str
    temps_livraison_sec: Decimal
    flag_duree_anomalie: bool
    qte: Decimal
    prix_commande: Decimal


@dataclass
class ValidationResult:
    """Full extraction/validation output and reconciliation counters."""

    source_files: list[str] = field(default_factory=list)
    raw_rows: int = 0
    parsed_rows: int = 0
    malformed_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    anomaly_duration_rows: int = 0
    accepted_records: list[ValidatedRecord] = field(default_factory=list)
    rejected_records: list[RejectedRecord] = field(default_factory=list)
    rejected_file_path: Path | None = None

    @property
    def is_reconciled(self) -> bool:
        return (
            self.raw_rows == self.parsed_rows + self.malformed_rows
            and self.parsed_rows == self.accepted_rows + self.rejected_rows
        )


@dataclass
class ETLResult:
    """Structured result returned after running the full ETL process."""

    success: bool
    message: str
    validation: ValidationResult
    loaded_rows: int = 0
    dim_counts: dict[str, int] = field(default_factory=dict)
    duration_sec: float = 0.0
    orphan_fk_count: int = 0
    errors: list[str] = field(default_factory=list)


def preview_csv(source: Path | bytes | str, max_rows: int = 10, delimiter: str = ";") -> dict[str, object]:
    """Read raw CSV content and return 10-row preview plus structural counts."""
    if isinstance(source, Path):
        if not source.exists():
            raise FileNotFoundError(f"Fichier introuvable : {source}")
        text = source.read_text(encoding="utf-8-sig")
        name = source.name
    elif isinstance(source, bytes):
        text = source.decode("utf-8-sig")
        name = "fichier_importe.csv"
    else:
        text = source
        name = "source.csv"

    lines = text.splitlines()
    if not lines:
        raise ValueError(f"Le fichier {name} est vide.")

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header = next(reader, None)
    if not header:
        raise ValueError(f"En-tête CSV manquant dans {name}.")

    preview_rows: list[list[str]] = []
    raw_data_rows = 0
    for row in reader:
        raw_data_rows += 1
        if len(preview_rows) < max_rows:
            if len(row) == len(header):
                preview_rows.append(row)
            elif len(row) < len(header):
                preview_rows.append(row + [""] * (len(header) - len(row)))
            else:
                preview_rows.append(row[: len(header)])

    preview_df = pd.DataFrame(preview_rows, columns=header)
    return {
        "name": name,
        "columns": header,
        "column_count": len(header),
        "raw_row_count": raw_data_rows,
        "preview_df": preview_df,
    }


def parse_exact_int(raw: str) -> int:
    """Convert an integer or integral-valued float string to int without rounding."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("MISSING_REQUIRED_FIELD")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"INVALID_INTEGER:{cleaned}") from exc
    if not dec.is_finite() or dec != dec.to_integral_value():
        raise ValueError(f"NON_INTEGRAL_ID:{cleaned}")
    return int(dec)


def parse_delivery_date(raw: str) -> datetime:
    """Parse DateLivraison strictly using DD/MM/YYYY HH:MM format."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("MISSING_DATE")
    try:
        return datetime.strptime(cleaned, "%d/%m/%Y %H:%M")
    except ValueError as exc:
        raise ValueError(f"INVALID_DATE_FORMAT:{cleaned}") from exc


def parse_delivery_duration(raw: str) -> tuple[Decimal, bool]:
    """Validate MM:SS.s format (SS < 60), convert to seconds, and flag > 1440 min."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("MISSING_DURATION")
    match = DURATION_PATTERN.match(cleaned)
    if not match:
        raise ValueError(f"INVALID_DELIVERY_DURATION_FORMAT:{cleaned}")
    mins = int(match.group(1))
    secs = int(match.group(2))
    frac = Decimal(f"0.{match.group(3)}") if match.group(3) else Decimal("0")
    if secs >= 60:
        raise ValueError(f"INVALID_DURATION_SECONDS_GE_60:{cleaned}")
    total_seconds = Decimal(mins * 60 + secs) + frac
    is_anomaly = mins > MAX_NORMAL_DURATION_MINUTES
    return total_seconds, is_anomaly


def parse_positive_decimal(raw: str, max_scale: int, field_name: str) -> Decimal:
    """Parse strictly positive decimal value respecting max decimal scale."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError(f"MISSING_{field_name.upper()}")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"INVALID_NUMERIC_{field_name.upper()}:{cleaned}") from exc
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"NON_POSITIVE_{field_name.upper()}:{cleaned}")
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and (-exponent) > max_scale:
        raise ValueError(f"PRECISION_EXCEEDED_{field_name.upper()}:{cleaned}")
    return dec


def _validate_row(row: list[str]) -> ValidatedRecord:
    """Validate and convert a 9-column parsed row into a ValidatedRecord."""
    if all(cell.strip() == "" for cell in row):
        raise ValueError("EMPTY_ROW")

    source_id = parse_exact_int(row[0])
    nom_fournisseur = row[1].strip()
    if not nom_fournisseur:
        raise ValueError("MISSING_SUPPLIER_NAME")

    adresse_source = row[2].strip()
    if not adresse_source:
        raise ValueError("MISSING_SUPPLIER_ADDRESS")

    code_pays_origine = parse_exact_int(row[3])
    code_pays_livraison = parse_exact_int(row[4])
    date_livraison = parse_delivery_date(row[5])
    temps_sec, flag_anomalie = parse_delivery_duration(row[6])
    qte = parse_positive_decimal(row[7], max_scale=2, field_name="Qte")
    prix = parse_positive_decimal(row[8], max_scale=4, field_name="PrixCommande")

    return ValidatedRecord(
        source_id=source_id,
        nom_fournisseur=nom_fournisseur,
        adresse_fournisseur_source=adresse_source,
        code_pays_origine=code_pays_origine,
        code_pays_livraison=code_pays_livraison,
        date_livraison=date_livraison,
        temps_livraison_brut=row[6].strip(),
        temps_livraison_sec=temps_sec,
        flag_duree_anomalie=flag_anomalie,
        qte=qte,
        prix_commande=prix,
    )


def _write_rejected_log(rejected: list[RejectedRecord], rejected_dir: Path) -> Path:
    """Persist rejected records with source line numbers and reasons to CSV."""
    rejected_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = rejected_dir / f"rejected_records_{ts}.csv"
    latest_path = rejected_dir / "rejected_records_latest.csv"

    for target in (out_path, latest_path):
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(["source_file", "line_number", "reason", "raw_record"])
            for rec in rejected:
                writer.writerow([rec.source_file, rec.line_number, rec.reason, rec.raw_record])
    return out_path


def extract_and_validate_csv(
    sources: Iterable[Path | tuple[str, bytes]],
    rejected_dir: Path | None = None,
    write_rejected_file: bool = True,
) -> ValidationResult:
    """Extract, validate, and reconcile one or more CSV sources."""
    result = ValidationResult()
    seen_records: dict[int, tuple[str, ...]] = {}

    for item in sources:
        if isinstance(item, Path):
            if not item.exists():
                raise FileNotFoundError(f"Fichier source introuvable : {item}")
            source_name = item.name
            try:
                text = item.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Encodage UTF-8 invalide dans {source_name} : {exc}") from exc
        else:
            source_name, raw_bytes = item
            try:
                text = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Encodage UTF-8 invalide dans {source_name} : {exc}") from exc

        result.source_files.append(source_name)
        lines = text.splitlines()
        if not lines:
            raise ValueError(f"Le fichier {source_name} est vide.")

        header = next(csv.reader([lines[0]], delimiter=";"))
        if [col.strip() for col in header] != EXPECTED_COLUMNS:
            raise ValueError(
                f"Colonnes inattendues dans {source_name}. Attendu: {EXPECTED_COLUMNS}, reçu: {header}"
            )

        for line_number, raw_line in enumerate(lines[1:], start=2):
            result.raw_rows += 1
            try:
                parsed = next(csv.reader([raw_line], delimiter=";"))
            except csv.Error as exc:
                result.malformed_rows += 1
                result.rejected_records.append(
                    RejectedRecord(source_name, line_number, f"MALFORMED_CSV:{exc}", raw_line)
                )
                continue

            if len(parsed) != len(EXPECTED_COLUMNS):
                result.malformed_rows += 1
                result.rejected_records.append(
                    RejectedRecord(
                        source_name,
                        line_number,
                        f"MALFORMED_COLUMN_COUNT:{len(parsed)}",
                        raw_line,
                    )
                )
                continue

            result.parsed_rows += 1
            try:
                validated = _validate_row(parsed)
            except ValueError as exc:
                result.rejected_rows += 1
                result.rejected_records.append(RejectedRecord(source_name, line_number, str(exc), raw_line))
                continue

            # Explicit business rule: reject exact duplicate rows (e.g. id=6 on line 8),
            # or conflicting duplicate source_id values.
            normalized_tuple = tuple(c.strip() for c in parsed)
            if validated.source_id in seen_records:
                reason = (
                    "EXACT_DUPLICATE_ROW"
                    if seen_records[validated.source_id] == normalized_tuple
                    else "DUPLICATE_SOURCE_ID"
                )
                result.rejected_rows += 1
                result.rejected_records.append(RejectedRecord(source_name, line_number, reason, raw_line))
                continue

            seen_records[validated.source_id] = normalized_tuple
            if validated.flag_duree_anomalie:
                result.anomaly_duration_rows += 1
            result.accepted_records.append(validated)
            result.accepted_rows += 1

    if write_rejected_file:
        target_dir = rejected_dir or REJECTED_DIR
        result.rejected_file_path = _write_rejected_log(result.rejected_records, target_dir)

    return result


def _log_etl_run(
    cfg: DBConfig,
    started_at: datetime,
    finished_at: datetime,
    duration_sec: float,
    validation: ValidationResult,
    loaded_rows: int,
    status: str,
    error_message: str | None = None,
) -> None:
    """Persist ETL execution audit entry in its own transaction."""
    conn = psycopg2.connect(**cfg.to_psycopg2_kwargs(), connect_timeout=5)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO dw.etl_run_log (
                        started_at, finished_at, duration_sec, source_files,
                        raw_rows, parsed_rows, malformed_rows,
                        accepted_rows, rejected_rows, loaded_rows,
                        status, error_message
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        started_at,
                        finished_at,
                        round(duration_sec, 3),
                        ", ".join(validation.source_files) or "N/A",
                        validation.raw_rows,
                        validation.parsed_rows,
                        validation.malformed_rows,
                        validation.accepted_rows,
                        validation.rejected_rows + validation.malformed_rows,
                        loaded_rows,
                        status,
                        error_message,
                    ),
                )
    finally:
        conn.close()


def run_etl(
    cfg: DBConfig,
    sources: Iterable[Path | tuple[str, bytes]],
    rejected_dir: Path | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> ETLResult:
    """Run full validated ETL pipeline using pygrametl inside a single DW transaction."""
    start_perf = time.perf_counter()
    started_at = datetime.now(timezone.utc)

    def _notify(pct: float, label: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, label)

    _notify(0.05, "Lecture et validation des données sources...")
    try:
        validation = extract_and_validate_csv(sources, rejected_dir=rejected_dir, write_rejected_file=True)
    except Exception as exc:
        duration = time.perf_counter() - start_perf
        empty_val = ValidationResult()
        return ETLResult(
            success=False,
            message=f"Erreur lors de la lecture ou validation CSV : {exc}",
            validation=empty_val,
            duration_sec=duration,
            errors=[str(exc)],
        )

    if validation.accepted_rows == 0:
        duration = time.perf_counter() - start_perf
        return ETLResult(
            success=False,
            message="Aucune ligne valide à charger dans l'entrepôt de données.",
            validation=validation,
            duration_sec=duration,
            errors=["Aucune ligne acceptée après validation."],
        )

    _notify(0.25, "Connexion à PostgreSQL et initialisation pygrametl...")
    pgconn = None
    wrapper = None
    try:
        pgconn = psycopg2.connect(**cfg.to_psycopg2_kwargs(), connect_timeout=10)
        pgconn.autocommit = False
        wrapper = pygrametl.ConnectionWrapper(connection=pgconn)
        wrapper.setasdefault()

        # Sequential idfinder seeded from current max SK so repeated runs stay consistent
        def _next_sk_generator(table_name: str, pk_col: str) -> Callable[[dict, dict], int]:
            with pgconn.cursor() as cur:
                cur.execute(f"SELECT COALESCE(MAX({pk_col}), 0) FROM {table_name};")
                state = {"current": int(cur.fetchone()[0])}

            def _next_id(_row: dict, _namemapping: dict | None = None) -> int:
                state["current"] += 1
                return state["current"]

            return _next_id

        dim_pays = CachedDimension(
            name="dw.dim_pays",
            key="pays_sk",
            attributes=["code_pays_source", "libelle_pays", "est_code_special"],
            lookupatts=["code_pays_source"],
            idfinder=_next_sk_generator("dw.dim_pays", "pays_sk"),
            prefill=True,
            targetconnection=wrapper,
        )

        dim_fournisseur = CachedDimension(
            name="dw.dim_fournisseur",
            key="fournisseur_sk",
            attributes=["nom_fournisseur", "derniere_adresse_observee"],
            lookupatts=["nom_fournisseur"],
            idfinder=_next_sk_generator("dw.dim_fournisseur", "fournisseur_sk"),
            prefill=True,
            targetconnection=wrapper,
        )

        dim_temps = CachedDimension(
            name="dw.dim_temps",
            key="temps_sk",
            attributes=[
                "date_complete",
                "annee",
                "trimestre",
                "trimestre_libelle",
                "mois",
                "mois_libelle",
                "jour",
                "jour_libelle",
                "jour_semaine",
            ],
            lookupatts=["date_complete"],
            idfinder=lambda row, _nm=None: int(row["date_complete"].strftime("%Y%m%d")),
            prefill=True,
            targetconnection=wrapper,
        )

        fact_table = BatchFactTable(
            name="dw.fact_livraison",
            keyrefs=[
                "source_id",
                "fournisseur_sk",
                "pays_origine_sk",
                "pays_livraison_sk",
                "temps_sk",
            ],
            measures=[
                "heure_livraison",
                "heure_jour",
                "adresse_fournisseur_source",
                "temps_livraison_brut",
                "temps_livraison_sec",
                "flag_duree_anomalie",
                "qte",
                "prix_commande",
            ],
            batchsize=500,
            targetconnection=wrapper,
        )

        _notify(0.40, "Chargement des dimensions (Pays, Fournisseur, Temps)...")
        # Track latest address per supplier chronologically
        latest_addr_by_supplier: dict[str, tuple[datetime, str]] = {}
        for rec in validation.accepted_records:
            prev = latest_addr_by_supplier.get(rec.nom_fournisseur)
            if prev is None or rec.date_livraison >= prev[0]:
                latest_addr_by_supplier[rec.nom_fournisseur] = (
                    rec.date_livraison,
                    rec.adresse_fournisseur_source,
                )

        # Transactional full-refresh of fact table guarantees zero duplicates on re-run
        with pgconn.cursor() as cur:
            cur.execute("TRUNCATE TABLE dw.fact_livraison RESTART IDENTITY;")

        total = len(validation.accepted_records)
        _notify(0.55, "Chargement des faits avec pygrametl (BatchFactTable)...")
        for idx, rec in enumerate(validation.accepted_records, start=1):
            pays_orig_sk = dim_pays.ensure(
                {
                    "code_pays_source": rec.code_pays_origine,
                    "libelle_pays": f"Pays {rec.code_pays_origine}",
                    "est_code_special": not (1 <= rec.code_pays_origine <= 50),
                }
            )
            pays_dest_sk = dim_pays.ensure(
                {
                    "code_pays_source": rec.code_pays_livraison,
                    "libelle_pays": f"Pays {rec.code_pays_livraison}",
                    "est_code_special": not (1 <= rec.code_pays_livraison <= 50),
                }
            )
            fournisseur_sk = dim_fournisseur.ensure(
                {
                    "nom_fournisseur": rec.nom_fournisseur,
                    "derniere_adresse_observee": latest_addr_by_supplier[rec.nom_fournisseur][1],
                }
            )
            dt = rec.date_livraison
            d_only = dt.date()
            trimestre = (dt.month - 1) // 3 + 1
            temps_sk = dim_temps.ensure(
                {
                    "date_complete": d_only,
                    "annee": dt.year,
                    "trimestre": trimestre,
                    "trimestre_libelle": f"T{trimestre}",
                    "mois": dt.month,
                    "mois_libelle": FRENCH_MONTHS[dt.month],
                    "jour": dt.day,
                    "jour_libelle": d_only.isoformat(),
                    "jour_semaine": FRENCH_WEEKDAYS[dt.weekday()],
                }
            )

            fact_table.insert(
                {
                    "source_id": rec.source_id,
                    "fournisseur_sk": fournisseur_sk,
                    "pays_origine_sk": pays_orig_sk,
                    "pays_livraison_sk": pays_dest_sk,
                    "temps_sk": temps_sk,
                    "heure_livraison": dt.time(),
                    "heure_jour": dt.hour,
                    "adresse_fournisseur_source": rec.adresse_fournisseur_source,
                    "temps_livraison_brut": rec.temps_livraison_brut,
                    "temps_livraison_sec": rec.temps_livraison_sec,
                    "flag_duree_anomalie": rec.flag_duree_anomalie,
                    "qte": rec.qte,
                    "prix_commande": rec.prix_commande,
                }
            )

            if idx % 1000 == 0:
                _notify(0.55 + 0.30 * (idx / total), f"Insertion des livraisons : {idx}/{total}...")

        fact_table.endload()

        _notify(0.88, "Mise à jour des attributs descriptifs et vérification d'intégrité...")
        with pgconn.cursor() as cur:
            for nom_fourn, (_, latest_addr) in latest_addr_by_supplier.items():
                cur.execute(
                    """
                    UPDATE dw.dim_fournisseur
                    SET derniere_adresse_observee = %s
                    WHERE nom_fournisseur = %s AND derniere_adresse_observee <> %s;
                    """,
                    (latest_addr, nom_fourn, latest_addr),
                )

            cur.execute("SELECT COUNT(*) FROM dw.fact_livraison;")
            loaded_rows = int(cur.fetchone()[0])
            if loaded_rows != validation.accepted_rows:
                raise RuntimeError(
                    f"Incohérence de réconciliation : {loaded_rows} chargées vs {validation.accepted_rows} acceptées."
                )

            cur.execute(
                """
                SELECT COUNT(*)
                FROM dw.fact_livraison f
                LEFT JOIN dw.dim_fournisseur sup ON f.fournisseur_sk = sup.fournisseur_sk
                LEFT JOIN dw.dim_pays po ON f.pays_origine_sk = po.pays_sk
                LEFT JOIN dw.dim_pays pl ON f.pays_livraison_sk = pl.pays_sk
                LEFT JOIN dw.dim_temps t ON f.temps_sk = t.temps_sk
                WHERE sup.fournisseur_sk IS NULL
                   OR po.pays_sk IS NULL
                   OR pl.pays_sk IS NULL
                   OR t.temps_sk IS NULL;
                """
            )
            orphan_count = int(cur.fetchone()[0])
            if orphan_count > 0:
                raise RuntimeError(f"Clés étrangères orphelines détectées : {orphan_count}")

            dim_counts: dict[str, int] = {}
            for tbl in ("dim_fournisseur", "dim_pays", "dim_temps", "fact_livraison"):
                cur.execute(f"SELECT COUNT(*) FROM dw.{tbl};")
                dim_counts[tbl] = int(cur.fetchone()[0])

        wrapper.commit()
        duration = time.perf_counter() - start_perf
        finished_at = datetime.now(timezone.utc)
        _log_etl_run(cfg, started_at, finished_at, duration, validation, loaded_rows, "SUCCESS", None)
        _notify(1.0, "ETL terminé avec succès.")

        return ETLResult(
            success=True,
            message=(
                f"ETL réussi en {duration:.2f} s : {loaded_rows} livraisons chargées "
                f"({validation.rejected_rows + validation.malformed_rows} lignes rejetées)."
            ),
            validation=validation,
            loaded_rows=loaded_rows,
            dim_counts=dim_counts,
            duration_sec=duration,
            orphan_fk_count=orphan_count,
        )
    except Exception as exc:
        if wrapper is not None:
            try:
                wrapper.rollback()
            except Exception:
                pass
        elif pgconn is not None:
            try:
                pgconn.rollback()
            except Exception:
                pass

        duration = time.perf_counter() - start_perf
        finished_at = datetime.now(timezone.utc)
        err_msg = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        try:
            _log_etl_run(cfg, started_at, finished_at, duration, validation, 0, "FAILED", err_msg)
        except Exception:
            pass
        return ETLResult(
            success=False,
            message=f"Échec de l'ETL (rollback effectué) : {err_msg}",
            validation=validation,
            loaded_rows=0,
            duration_sec=duration,
            errors=[err_msg],
        )
    finally:
        if wrapper is not None:
            try:
                wrapper.close()
            except Exception:
                pass
        elif pgconn is not None:
            try:
                pgconn.close()
            except Exception:
                pass
