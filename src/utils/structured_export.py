from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

from src.config.settings import settings


EXPORT_BASENAME = "nanozyme_structured_dataset"
STRUCTURED_FIELDS = [
    "paper_id",
    "title",
    "authors",
    "year",
    "journal",
    "doi",
    "pmid",
    "abstract",
    "pdf_path",
    "source_url",
    "extraction_status",
    "overall_confidence",
    "conflict_count",
    "nanozyme_type",
    "composition",
    "size_nm",
    "morphology",
    "synthesis_method",
    "synthesis_temperature_celsius",
    "substrates",
    "enzyme_mimicking",
    "kinetics_count",
    "application_field",
    "detection_target",
    "figures_count",
    "run_id",
    "schema_version",
    "field_status_summary",
    "review_state",
    "evidence_count",
    "recorded_at",
]


def _output_dir() -> Path:
    path = Path(settings.output_path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _list_to_text(values) -> str | None:
    if not values:
        return None
    cleaned = [str(value) for value in values if value not in (None, "")]
    return ", ".join(cleaned) if cleaned else None


def build_flattened_record_from_paper_data(
    paper_data: dict,
    *,
    recorded_at: str,
) -> dict[str, object | None]:
    nanozyme = paper_data.get("nanozyme") or {}
    synthesis = paper_data.get("synthesis") or {}
    kinetics = paper_data.get("kinetics") or []
    application = paper_data.get("application") or {}
    figures = paper_data.get("figures") or []

    unique_substrates = list(dict.fromkeys(k.get("substrate") for k in kinetics if k.get("substrate")))
    unique_enzymes = list(
        dict.fromkeys(k.get("enzyme_mimicking") for k in kinetics if k.get("enzyme_mimicking"))
    )

    record = {
        "paper_id": paper_data.get("paper_id"),
        "title": paper_data.get("title"),
        "authors": json.dumps(paper_data.get("authors", []), ensure_ascii=False, default=str),
        "year": paper_data.get("year"),
        "journal": paper_data.get("journal"),
        "doi": paper_data.get("doi"),
        "pmid": paper_data.get("pmid"),
        "abstract": paper_data.get("abstract"),
        "pdf_path": paper_data.get("pdf_path"),
        "source_url": paper_data.get("source_url"),
        "extraction_status": paper_data.get("extraction_status", "pending"),
        "overall_confidence": paper_data.get("overall_confidence", 0.0),
        "conflict_count": paper_data.get("conflict_count", 0),
        "nanozyme_type": nanozyme.get("nanozyme_type"),
        "composition": nanozyme.get("composition"),
        "size_nm": nanozyme.get("size_nm"),
        "morphology": nanozyme.get("morphology"),
        "synthesis_method": synthesis.get("method"),
        "synthesis_temperature_celsius": synthesis.get("temperature_celsius"),
        "substrates": _list_to_text(unique_substrates),
        "enzyme_mimicking": _list_to_text(unique_enzymes),
        "kinetics_count": len(kinetics),
        "application_field": application.get("application_field"),
        "detection_target": application.get("detection_target"),
        "figures_count": len(figures),
        "run_id": paper_data.get("run_id"),
        "schema_version": paper_data.get("schema_version"),
        "field_status_summary": paper_data.get("field_status_summary"),
        "review_state": paper_data.get("review_state"),
        "evidence_count": paper_data.get("evidence_count"),
        "recorded_at": recorded_at,
    }
    return {field: record.get(field) for field in STRUCTURED_FIELDS}


def _history_table_available(conn: sqlite3.Connection) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'structured_records'"
    )
    return cursor.fetchone() is not None


def _fetch_history_rows(conn: sqlite3.Connection) -> list[dict]:
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            paper_id,
            title,
            authors,
            year,
            journal,
            doi,
            pmid,
            abstract,
            pdf_path,
            source_url,
            extraction_status,
            overall_confidence,
            conflict_count,
            nanozyme_type,
            composition,
            size_nm,
            morphology,
            synthesis_method,
            synthesis_temperature_celsius,
            substrates,
            enzyme_mimicking,
            kinetics_count,
            application_field,
            detection_target,
            figures_count,
            run_id,
            schema_version,
            field_status_summary,
            review_state,
            evidence_count,
            recorded_at
        FROM structured_records
        ORDER BY recorded_at DESC, id DESC
        """
    )
    return [dict(row) for row in cursor.fetchall()]


def _fetch_paper_rows(conn: sqlite3.Connection) -> list[dict]:
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            p.paper_id,
            p.title,
            p.authors,
            p.year,
            p.journal,
            p.doi,
            p.pmid,
            p.abstract,
            p.pdf_path,
            p.source_url,
            p.extraction_status,
            p.overall_confidence,
            p.conflict_count,
            (
                SELECT n.nanozyme_type
                FROM nanozyme_data n
                WHERE n.paper_id = p.paper_id
                LIMIT 1
            ) AS nanozyme_type,
            (
                SELECT n.composition
                FROM nanozyme_data n
                WHERE n.paper_id = p.paper_id
                LIMIT 1
            ) AS composition,
            (
                SELECT n.size_nm
                FROM nanozyme_data n
                WHERE n.paper_id = p.paper_id
                LIMIT 1
            ) AS size_nm,
            (
                SELECT n.morphology
                FROM nanozyme_data n
                WHERE n.paper_id = p.paper_id
                LIMIT 1
            ) AS morphology,
            (
                SELECT s.method
                FROM synthesis_data s
                WHERE s.paper_id = p.paper_id
                LIMIT 1
            ) AS synthesis_method,
            (
                SELECT s.temperature_celsius
                FROM synthesis_data s
                WHERE s.paper_id = p.paper_id
                LIMIT 1
            ) AS synthesis_temperature_celsius,
            (
                SELECT GROUP_CONCAT(DISTINCT k.substrate)
                FROM kinetics_data k
                WHERE k.paper_id = p.paper_id
            ) AS substrates,
            (
                SELECT GROUP_CONCAT(DISTINCT k.enzyme_mimicking)
                FROM kinetics_data k
                WHERE k.paper_id = p.paper_id
            ) AS enzyme_mimicking,
            (
                SELECT COUNT(*)
                FROM kinetics_data k
                WHERE k.paper_id = p.paper_id
            ) AS kinetics_count,
            (
                SELECT a.application_field
                FROM application_data a
                WHERE a.paper_id = p.paper_id
                LIMIT 1
            ) AS application_field,
            (
                SELECT a.detection_target
                FROM application_data a
                WHERE a.paper_id = p.paper_id
                LIMIT 1
            ) AS detection_target,
            (
                SELECT COUNT(*)
                FROM figures_data f
                WHERE f.paper_id = p.paper_id
            ) AS figures_count,
            COALESCE(p.updated_at, p.created_at) AS recorded_at
        FROM papers p
        ORDER BY COALESCE(p.updated_at, p.created_at) DESC, p.paper_id DESC
        """
    )
    return [dict(row) for row in cursor.fetchall()]


def fetch_flattened_rows(conn: sqlite3.Connection) -> list[dict]:
    if _history_table_available(conn):
        return _fetch_history_rows(conn)
    return _fetch_paper_rows(conn)


def export_structured_dataset(conn: sqlite3.Connection | None = None) -> dict[str, str | int]:
    managed_conn = conn is None
    if conn is None:
        from src.agents.database_agent import get_sqlite_conn

        conn = get_sqlite_conn()

    rows = fetch_flattened_rows(conn)
    output_dir = _output_dir()
    csv_path = output_dir / f"{EXPORT_BASENAME}.csv"
    jsonl_path = output_dir / f"{EXPORT_BASENAME}.jsonl"
    fieldnames = list(rows[0].keys()) if rows else list(STRUCTURED_FIELDS)

    with csv_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

    with jsonl_path.open("w", encoding="utf-8") as jsonl_file:
        for row in rows:
            jsonl_file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    if managed_conn:
        conn.close()

    return {
        "rows": len(rows),
        "csv_path": str(csv_path),
        "jsonl_path": str(jsonl_path),
    }
