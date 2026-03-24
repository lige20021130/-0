from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from loguru import logger

from src.models.canonical import CanonicalExtractionDocument, FieldStatus
from src.utils.structured_export import STRUCTURED_FIELDS, build_flattened_record_from_paper_data, export_structured_dataset


def _first_or_none(items):
    return items[0] if items else None


def _canonical_to_paper_data(doc: CanonicalExtractionDocument) -> dict:
    entity = _first_or_none(doc.entities)
    activity = _first_or_none(doc.activities)
    nanozyme_type = entity.nanozyme_type.value if entity else None
    application_field = activity.application_field.value if activity and activity.application_field else None
    return {
        "paper_id": doc.paper.paper_id,
        "title": doc.paper.title,
        "authors": doc.paper.authors,
        "year": doc.paper.year,
        "journal": doc.paper.journal,
        "doi": doc.paper.doi,
        "pmid": doc.paper.pmid,
        "abstract": doc.paper.abstract,
        "pdf_path": doc.paper.pdf_path,
        "source_url": doc.paper.source_url,
        "extraction_status": "done",
        "overall_confidence": max(
            [field.confidence for field in [
                entity.nanozyme_type if entity else None,
                activity.enzyme_mimicking if activity else None,
                *[kinetics.km for kinetics in doc.kinetics],
                *[kinetics.vmax for kinetics in doc.kinetics],
            ] if field is not None] or [0.0]
        ),
        "conflict_count": sum(1 for verification in doc.verifications if verification.assigned_status == FieldStatus.CONFLICTED),
        "nanozyme": {
            "nanozyme_type": nanozyme_type,
            "composition": nanozyme_type,
            "size_nm": None,
            "size_range": None,
            "morphology": None,
            "surface_modification": None,
            "crystal_structure": None,
        },
        "synthesis": {},
        "kinetics": [
            {
                "substrate": activity.substrate.value if activity else None,
                "assay_method": kinetics.assay_method.value,
                "km_mM": kinetics.km.value,
                "vmax_uM_s": kinetics.vmax.value,
                "enzyme_mimicking": activity.enzyme_mimicking.value if activity else None,
                "source": "canonical",
                "conflict_status": "conflict" if (
                    kinetics.km.status == FieldStatus.CONFLICTED or kinetics.vmax.status == FieldStatus.CONFLICTED
                ) else "ok",
                "conflict_note": None,
            }
            for kinetics in doc.kinetics
        ] if activity or doc.kinetics else [],
        "application": {
            "application_field": application_field,
            "detection_target": None,
            "lod_nM": None,
            "linear_range": None,
            "sample_matrix": None,
            "in_vivo_vitro": None,
        },
        "figures": [],
    }


def export_primary_entity(doc: CanonicalExtractionDocument) -> dict:
    return (_canonical_to_paper_data(doc).get("nanozyme") or {}).copy()


def export_primary_kinetics(doc: CanonicalExtractionDocument) -> dict:
    kinetics = _canonical_to_paper_data(doc).get("kinetics") or []
    return kinetics[0] if kinetics else {}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    cursor = conn.cursor()
    cursor.execute(f"PRAGMA table_info({table_name})")
    return {row[1] for row in cursor.fetchall()}


def _insert_paper_compatible(conn: sqlite3.Connection, payload: dict) -> None:
    paper_columns = _table_columns(conn, "papers")
    cursor = conn.cursor()
    paper_id = payload["paper_id"]
    now_iso = datetime.now().isoformat()
    file_name = Path(payload.get("pdf_path") or f"{paper_id}.pdf").name

    if "file_name" in paper_columns:
        cursor.execute("DELETE FROM papers WHERE paper_id = ?", (paper_id,))
        insert_data = {
            "file_name": file_name,
            "title": payload.get("title"),
            "authors": json.dumps(payload.get("authors", []), ensure_ascii=False),
            "abstract": payload.get("abstract"),
            "publication_date": str(payload.get("year")) if payload.get("year") else None,
            "doi": payload.get("doi"),
            "journal": payload.get("journal"),
            "year": payload.get("year"),
            "paper_id": paper_id,
            "extraction_status": payload.get("extraction_status", "done"),
            "overall_confidence": payload.get("overall_confidence", 0.0),
            "conflict_count": payload.get("conflict_count", 0),
            "updated_at": now_iso,
            "source_url": payload.get("source_url"),
            "pdf_path": payload.get("pdf_path"),
            "pmid": payload.get("pmid"),
            "created_at": now_iso,
        }
        present = {key: value for key, value in insert_data.items() if key in paper_columns}
        cursor.execute(
            f"INSERT INTO papers ({', '.join(present.keys())}) VALUES ({', '.join(['?'] * len(present))})",
            tuple(present.values()),
        )
    else:
        cursor.execute(
            """
            INSERT OR REPLACE INTO papers
            (paper_id, title, authors, year, journal, doi, pmid, abstract,
             pdf_path, source_url, extraction_status, overall_confidence,
             conflict_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                paper_id,
                payload.get("title"),
                json.dumps(payload.get("authors", []), ensure_ascii=False),
                payload.get("year"),
                payload.get("journal"),
                payload.get("doi"),
                payload.get("pmid"),
                payload.get("abstract"),
                payload.get("pdf_path"),
                payload.get("source_url"),
                payload.get("extraction_status", "done"),
                payload.get("overall_confidence", 0.0),
                payload.get("conflict_count", 0),
                now_iso,
                now_iso,
            ),
        )


def _insert_nanozyme_compatible(conn: sqlite3.Connection, payload: dict) -> int:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM nanozyme_data WHERE paper_id = ?", (payload["paper_id"],))
    columns = _table_columns(conn, "nanozyme_data")
    nanozyme = payload.get("nanozyme") or {}
    activity = (payload.get("kinetics") or [{}])[0]
    app = payload.get("application") or {}
    legacy_row = {
        "paper_id": payload["paper_id"],
        "nanozyme_type": nanozyme.get("nanozyme_type"),
        "composition": nanozyme.get("composition"),
        "size_nm": nanozyme.get("size_nm"),
        "morphology": nanozyme.get("morphology"),
        "enzyme_activity": activity.get("enzyme_mimicking"),
        "substrate": activity.get("substrate"),
        "assay_method": activity.get("assay_method"),
        "km": activity.get("km_mM"),
        "vmax": activity.get("vmax_uM_s"),
        "application": app.get("application_field"),
        "text_source": "canonical",
    }
    present = {key: value for key, value in legacy_row.items() if key in columns}
    if not present:
        return 0
    cursor.execute(
        f"INSERT INTO nanozyme_data ({', '.join(present.keys())}) VALUES ({', '.join(['?'] * len(present))})",
        tuple(present.values()),
    )
    return 1


def _insert_kinetics_compatible(conn: sqlite3.Connection, payload: dict) -> int:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM kinetics_data WHERE paper_id = ?", (payload["paper_id"],))
    rows = 0
    for kinetics in payload.get("kinetics") or []:
        row = {
            "paper_id": payload["paper_id"],
            "substrate": kinetics.get("substrate"),
            "assay_method": kinetics.get("assay_method"),
            "km_mM": kinetics.get("km_mM"),
            "vmax_uM_s": kinetics.get("vmax_uM_s"),
            "kcat_s": kinetics.get("kcat_s"),
            "optimal_ph": kinetics.get("optimal_ph"),
            "optimal_temp_celsius": kinetics.get("optimal_temp_celsius"),
            "enzyme_mimicking": kinetics.get("enzyme_mimicking"),
            "source": kinetics.get("source", "canonical"),
            "conflict_status": kinetics.get("conflict_status", "ok"),
            "conflict_note": kinetics.get("conflict_note"),
        }
        columns = _table_columns(conn, "kinetics_data")
        present = {key: value for key, value in row.items() if key in columns}
        cursor.execute(
            f"INSERT INTO kinetics_data ({', '.join(present.keys())}) VALUES ({', '.join(['?'] * len(present))})",
            tuple(present.values()),
        )
        rows += 1
    return rows


def _insert_application_compatible(conn: sqlite3.Connection, payload: dict) -> int:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM application_data WHERE paper_id = ?", (payload["paper_id"],))
    app = payload.get("application") or {}
    cursor.execute(
        """
        INSERT INTO application_data
        (paper_id, application_field, detection_target, lod_nM, linear_range, sample_matrix, in_vivo_vitro)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload["paper_id"],
            app.get("application_field"),
            app.get("detection_target"),
            app.get("lod_nM"),
            app.get("linear_range"),
            app.get("sample_matrix"),
            app.get("in_vivo_vitro"),
        ),
    )
    return 1


def export_canonical_to_legacy(doc: CanonicalExtractionDocument, conn: sqlite3.Connection) -> dict:
    payload = _canonical_to_paper_data(doc)
    try:
        _insert_paper_compatible(conn, payload)
        nanozyme_rows = _insert_nanozyme_compatible(conn, payload)
        kinetics_rows = _insert_kinetics_compatible(conn, payload)
        application_rows = _insert_application_compatible(conn, payload)
        conn.commit()
        parsed = {
            "status": "success",
            "paper_id": doc.paper.paper_id,
            "papers_written": 1,
            "nanozyme_rows_written": nanozyme_rows,
            "kinetics_rows_written": kinetics_rows,
            "application_rows_written": application_rows,
        }
        logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").info(
            "event=legacy_export_success run_id={} paper_id={} status={} papers_written={} nanozyme_rows_written={} kinetics_rows_written={}".format(
                doc.run_metadata.run_id,
                doc.paper.paper_id,
                parsed.get("status"),
                parsed.get("papers_written"),
                parsed.get("nanozyme_rows_written"),
                parsed.get("kinetics_rows_written"),
            )
        )
        return parsed
    except Exception:
        logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").exception(
            "event=legacy_export_fail run_id={} paper_id={}".format(
                doc.run_metadata.run_id,
                doc.paper.paper_id,
            )
        )
        raise


def append_structured_record_from_canonical(doc: CanonicalExtractionDocument, conn: sqlite3.Connection) -> None:
    payload = _canonical_to_paper_data(doc)
    row = build_flattened_record_from_paper_data(payload, recorded_at=datetime.now().isoformat())
    row["run_id"] = doc.run_metadata.run_id
    row["schema_version"] = doc.run_metadata.schema_version
    row["field_status_summary"] = json.dumps(
        {
            "nanozyme_type": doc.entities[0].nanozyme_type.status.value if doc.entities else None,
            "role": doc.entities[0].role.status.value if doc.entities else None,
            "enzyme_mimicking": doc.activities[0].enzyme_mimicking.status.value if doc.activities else None,
            "substrate": doc.activities[0].substrate.status.value if doc.activities else None,
            "km": doc.kinetics[0].km.status.value if doc.kinetics else None,
            "vmax": doc.kinetics[0].vmax.status.value if doc.kinetics else None,
        },
        ensure_ascii=False,
    )
    row["review_state"] = "pending" if any(item.review_required for item in doc.verifications) else "none"
    row["evidence_count"] = len(doc.evidences)
    cursor = conn.cursor()
    cursor.execute(
        f"""
        INSERT INTO structured_records ({", ".join(STRUCTURED_FIELDS)})
        VALUES ({", ".join(["?"] * len(STRUCTURED_FIELDS))})
        """,
        tuple(row.get(field) for field in STRUCTURED_FIELDS),
    )
    conn.commit()
    export_structured_dataset(conn)
    logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").info(
        "event=structured_record_success run_id={} paper_id={} evidence_count={} review_state={}".format(
            doc.run_metadata.run_id,
            doc.paper.paper_id,
            row["evidence_count"],
            row["review_state"],
        )
    )
