from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from loguru import logger

from src.models.canonical import CanonicalExtractionDocument, FieldStatus


def create_review_task(
    conn: sqlite3.Connection,
    *,
    paper_id: str,
    run_id: str,
    field_path: str,
    field_name: str,
    proposed_value,
    proposed_status: str,
    evidence_ids: list[str],
    issues: list[str],
) -> str:
    review_task_id = uuid.uuid4().hex
    now = datetime.now().isoformat()
    conn.execute(
        """
        INSERT INTO review_tasks
        (review_task_id, paper_id, run_id, field_path, field_name, proposed_value,
         proposed_status, evidence_ids, issues_json, state, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            review_task_id,
            paper_id,
            run_id,
            field_path,
            field_name,
            json.dumps(proposed_value, ensure_ascii=False, default=str),
            proposed_status,
            json.dumps(evidence_ids, ensure_ascii=False),
            json.dumps(issues, ensure_ascii=False),
            "pending",
            now,
            now,
        ),
    )
    conn.commit()
    logger.bind(trace_id=run_id[:12], category="p0_storage").info(
        "event=review_task_created run_id={} paper_id={} field_name={} proposed_status={} review_task_id={}".format(
            run_id,
            paper_id,
            field_name,
            proposed_status,
            review_task_id,
        )
    )
    return review_task_id


def create_review_tasks_for_document(doc: CanonicalExtractionDocument, conn: sqlite3.Connection) -> list[str]:
    review_ids: list[str] = []
    targets = []
    if doc.entities:
        entity = doc.entities[0]
        targets.extend([
            ("entities.ent_001.nanozyme_type", "nanozyme_type", entity.nanozyme_type),
            ("entities.ent_001.role", "role", entity.role),
        ])
    if doc.activities:
        activity = doc.activities[0]
        targets.extend([
            ("activities.act_001.enzyme_mimicking", "enzyme_mimicking", activity.enzyme_mimicking),
            ("activities.act_001.substrate", "substrate", activity.substrate),
        ])
        if activity.application_field and activity.application_field.status == FieldStatus.CONFLICTED:
            targets.append(("activities.act_001.application_field", "application_field", activity.application_field))
    if doc.kinetics:
        for kinetic in doc.kinetics:
            targets.extend([
                (f"kinetics.{kinetic.kinetic_id}.km", "km", kinetic.km),
                (f"kinetics.{kinetic.kinetic_id}.vmax", "vmax", kinetic.vmax),
            ])
    issues_by_field = {}
    for verification in doc.verifications:
        if verification.review_required:
            issues_by_field.setdefault(verification.field_name, []).extend(verification.issues)
    for field_path, field_name, value_obj in targets:
        if value_obj.status == FieldStatus.CONFLICTED or (
            value_obj.status == FieldStatus.AMBIGUOUS and field_name in {"role", "km", "vmax"}
        ):
            review_ids.append(
                create_review_task(
                    conn,
                    paper_id=doc.paper.paper_id,
                    run_id=doc.run_metadata.run_id,
                    field_path=field_path,
                    field_name=field_name,
                    proposed_value=value_obj.value,
                    proposed_status=value_obj.status.value,
                    evidence_ids=value_obj.evidence_ids,
                    issues=issues_by_field.get(field_name, []),
                )
            )
    logger.bind(trace_id=doc.run_metadata.run_id[:12], category="p0_storage").info(
        "event=review_task_summary run_id={} paper_id={} review_task_count={} fields={}".format(
            doc.run_metadata.run_id,
            doc.paper.paper_id,
            len(review_ids),
            [task[1] for task in targets if task[1] in {"nanozyme_type", "role", "enzyme_mimicking", "substrate", "km", "vmax", "application_field"}],
        )
    )
    return review_ids


def list_review_tasks(conn: sqlite3.Connection, state: str | None = None) -> list[dict]:
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    if state:
        cursor.execute("SELECT * FROM review_tasks WHERE state = ? ORDER BY created_at DESC", (state,))
    else:
        cursor.execute("SELECT * FROM review_tasks ORDER BY created_at DESC")
    return [dict(row) for row in cursor.fetchall()]


def get_review_task(conn: sqlite3.Connection, review_task_id: str) -> dict | None:
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM review_tasks WHERE review_task_id = ?", (review_task_id,))
    row = cursor.fetchone()
    return dict(row) if row else None


def resolve_review_task(conn: sqlite3.Connection, review_task_id: str, decision: dict) -> None:
    now = datetime.now().isoformat()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM review_tasks WHERE review_task_id = ?", (review_task_id,))
    task = cursor.fetchone()
    if not task:
        raise ValueError(f"Review task not found: {review_task_id}")

    conn.execute(
        """
        INSERT INTO review_decisions
        (decision_id, review_task_id, reviewer, decision, final_value, final_status, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            uuid.uuid4().hex,
            review_task_id,
            decision.get("reviewer", "system"),
            decision.get("decision", "confirm"),
            json.dumps(decision.get("final_value"), ensure_ascii=False, default=str),
            decision.get("final_status"),
            decision.get("note"),
            now,
        ),
    )
    conn.execute(
        "UPDATE review_tasks SET state = ?, updated_at = ? WHERE review_task_id = ?",
        ("resolved", now, review_task_id),
    )

    cursor.execute(
        "SELECT document_json FROM canonical_documents WHERE run_id = ?",
        (task["run_id"],),
    )
    row = cursor.fetchone()
    if row:
        payload = json.loads(row["document_json"])
        field_name = task["field_name"]
        final_status = decision.get("final_status") or task["proposed_status"]
        final_value = decision.get("final_value")

        if field_name == "nanozyme_type" and payload.get("entities"):
            payload["entities"][0]["nanozyme_type"]["value"] = final_value
            payload["entities"][0]["nanozyme_type"]["status"] = final_status
        elif field_name == "role" and payload.get("entities"):
            payload["entities"][0]["role"]["value"] = final_value
            payload["entities"][0]["role"]["status"] = final_status
        elif field_name == "enzyme_mimicking" and payload.get("activities"):
            payload["activities"][0]["enzyme_mimicking"]["value"] = final_value
            payload["activities"][0]["enzyme_mimicking"]["status"] = final_status
        elif field_name == "substrate" and payload.get("activities"):
            payload["activities"][0]["substrate"]["value"] = final_value
            payload["activities"][0]["substrate"]["status"] = final_status
        elif field_name in {"km", "vmax"} and payload.get("kinetics"):
            field_path = task["field_path"]
            target_kinetic_id = None
            if field_path and field_path.startswith("kinetics."):
                parts = field_path.split(".")
                if len(parts) >= 3:
                    target_kinetic_id = parts[1]
            target = None
            for kinetics in payload.get("kinetics", []):
                if target_kinetic_id is None or kinetics.get("kinetic_id") == target_kinetic_id:
                    target = kinetics
                    break
            if target:
                target[field_name]["value"] = final_value
                target[field_name]["status"] = final_status

        conn.execute(
            "UPDATE canonical_documents SET document_json = ? WHERE run_id = ?",
            (json.dumps(payload, ensure_ascii=False, default=str), task["run_id"]),
        )
    conn.commit()
