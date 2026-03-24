from __future__ import annotations

import json
import sqlite3
from loguru import logger

from src.models.canonical import CanonicalExtractionDocument


def save_canonical_document(doc: CanonicalExtractionDocument, conn: sqlite3.Connection) -> None:
    try:
        payload = json.dumps(doc.model_dump(), ensure_ascii=False, default=str)
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT OR REPLACE INTO canonical_documents
            (run_id, paper_id, schema_version, document_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                doc.run_metadata.run_id,
                doc.paper.paper_id,
                doc.run_metadata.schema_version,
                payload,
                doc.run_metadata.created_at,
            ),
        )
        conn.commit()
        logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").info(
            "event=canonical_save_success run_id={} paper_id={} schema_version={} bytes={}".format(
                doc.run_metadata.run_id,
                doc.paper.paper_id,
                doc.run_metadata.schema_version,
                len(payload.encode("utf-8")),
            )
        )
    except Exception:
        logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").exception(
            "event=canonical_save_fail run_id={} paper_id={} schema_version={}".format(
                doc.run_metadata.run_id,
                doc.paper.paper_id,
                doc.run_metadata.schema_version,
            )
        )
        raise


def load_latest_canonical_by_paper_id(paper_id: str, conn: sqlite3.Connection) -> CanonicalExtractionDocument | None:
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT document_json
        FROM canonical_documents
        WHERE paper_id = ?
        ORDER BY created_at DESC, rowid DESC
        LIMIT 1
        """,
        (paper_id,),
    )
    row = cursor.fetchone()
    if not row:
        return None
    return CanonicalExtractionDocument.model_validate(json.loads(row["document_json"]))
