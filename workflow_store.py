from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config.settings import settings

PIPELINE_STEPS = ("parse_pdf", "extract_entities", "build_graph", "save_to_db")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db_path() -> Path:
    path = Path(settings.workflow_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _artifact_root() -> Path:
    root = Path(settings.task_artifact_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path()), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_job_store() -> None:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS extraction_jobs (
            job_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL,
            pdf_path TEXT NOT NULL,
            requested_parser TEXT NOT NULL DEFAULT 'auto',
            celery_root_id TEXT,
            status TEXT NOT NULL DEFAULT 'PENDING',
            progress INTEGER NOT NULL DEFAULT 0,
            current_step TEXT,
            message TEXT,
            error TEXT,
            parser_name TEXT,
            result_path TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS extraction_steps (
            job_id TEXT NOT NULL,
            step_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            progress INTEGER NOT NULL DEFAULT 0,
            retries INTEGER NOT NULL DEFAULT 0,
            artifact_path TEXT,
            message TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (job_id, step_name),
            FOREIGN KEY (job_id) REFERENCES extraction_jobs(job_id)
        )
        """
    )
    conn.commit()
    conn.close()


def create_job(pdf_path: str, paper_id: str | None = None, requested_parser: str = "auto") -> dict[str, Any]:
    init_job_store()
    job_id = uuid.uuid4().hex
    paper_id = paper_id or Path(pdf_path).stem
    now = _utcnow()

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO extraction_jobs (
            job_id, paper_id, pdf_path, requested_parser, status, progress,
            current_step, message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'PENDING', 0, ?, ?, ?, ?)
        """,
        (job_id, paper_id, pdf_path, requested_parser, PIPELINE_STEPS[0], "queued", now, now),
    )
    for step in PIPELINE_STEPS:
        cursor.execute(
            """
            INSERT INTO extraction_steps (job_id, step_name, status, progress, retries, updated_at)
            VALUES (?, ?, 'PENDING', 0, 0, ?)
            """,
            (job_id, step, now),
        )
    conn.commit()
    conn.close()
    return get_job(job_id)


def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    init_job_store()
    fields["updated_at"] = _utcnow()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [job_id]
    conn = get_connection()
    conn.execute(f"UPDATE extraction_jobs SET {assignments} WHERE job_id = ?", values)
    conn.commit()
    conn.close()


def update_step(job_id: str, step_name: str, **fields: Any) -> None:
    if not fields:
        return
    init_job_store()
    fields["updated_at"] = _utcnow()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [job_id, step_name]
    conn = get_connection()
    conn.execute(
        f"UPDATE extraction_steps SET {assignments} WHERE job_id = ? AND step_name = ?",
        values,
    )
    conn.commit()
    conn.close()


def set_root_task_id(job_id: str, celery_root_id: str) -> None:
    update_job(job_id, celery_root_id=celery_root_id)


def job_exists(job_id: str) -> bool:
    conn = get_connection()
    row = conn.execute("SELECT 1 FROM extraction_jobs WHERE job_id = ?", (job_id,)).fetchone()
    conn.close()
    return row is not None


def get_job(job_id: str) -> dict[str, Any] | None:
    init_job_store()
    conn = get_connection()
    job_row = conn.execute("SELECT * FROM extraction_jobs WHERE job_id = ?", (job_id,)).fetchone()
    if job_row is None:
        conn.close()
        return None
    step_rows = conn.execute(
        "SELECT * FROM extraction_steps WHERE job_id = ? ORDER BY rowid ASC",
        (job_id,),
    ).fetchall()
    conn.close()
    job = dict(job_row)
    job["steps"] = [dict(row) for row in step_rows]
    job["workflow"] = {
        "canvas": "chain(parse_pdf, extract_entities, chord([build_graph], save_to_db))",
        "steps": list(PIPELINE_STEPS),
    }
    return job


def artifact_dir(job_id: str) -> Path:
    path = _artifact_root() / job_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def artifact_path(job_id: str, artifact_name: str) -> Path:
    return artifact_dir(job_id) / f"{artifact_name}.json"


def write_artifact(job_id: str, artifact_name: str, payload: Any) -> str:
    path = artifact_path(job_id, artifact_name)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temp_path.replace(path)
    return str(path)


def read_artifact(job_id: str, artifact_name: str) -> Any:
    path = artifact_path(job_id, artifact_name)
    return json.loads(path.read_text(encoding="utf-8"))


def has_artifact(job_id: str, artifact_name: str) -> bool:
    return artifact_path(job_id, artifact_name).exists()
