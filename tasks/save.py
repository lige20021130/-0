from __future__ import annotations

import json

from celery_app import celery_app
from src.agents.database_agent import SQLiteSaveTool, get_sqlite_conn, init_sqlite_tables
from tasks.common import PipelineTask, build_save_payload, load_artifact, persist_artifact
from workflow_store import has_artifact, read_artifact, update_job


@celery_app.task(bind=True, base=PipelineTask, name="tasks.save.save_to_db")
def save_to_db(self, graph_results: list[dict], job_id: str) -> dict:
    del graph_results
    self.report(job_id, 90, "Persisting extraction result", status="STARTED")

    if has_artifact(job_id, "save_result"):
        saved = read_artifact(job_id, "save_result")
        update_job(job_id, status="SUCCESS", progress=100, current_step="save_to_db", result_path=saved.get("artifact_path"))
        self.report(job_id, 100, "Reused existing save result", status="SUCCESS")
        return saved

    parsed = load_artifact(job_id, "parsed")
    entities = load_artifact(job_id, "entities")
    graph = load_artifact(job_id, "graph")
    payload = build_save_payload(job_id, parsed, entities, graph)

    init_sqlite_tables()
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    paper_id = payload["paper_id"]
    for table_name in ("nanozyme_data", "synthesis_data", "kinetics_data", "application_data", "figures_data"):
        cursor.execute(f"DELETE FROM {table_name} WHERE paper_id = ?", (paper_id,))
    cursor.execute("DELETE FROM papers WHERE paper_id = ?", (paper_id,))
    conn.commit()
    conn.close()

    raw_result = SQLiteSaveTool()._run(payload)
    parsed_result = json.loads(raw_result)
    if parsed_result.get("status") != "success":
        raise RuntimeError(parsed_result.get("error", "SQLite save failed"))

    artifact_payload = {
        "job_id": job_id,
        "paper_id": paper_id,
        "status": "success",
        "db_result": parsed_result,
        "graph_path": str(persist_artifact(job_id, "graph_snapshot", graph, "save_to_db")),
    }
    artifact_path = persist_artifact(job_id, "save_result", artifact_payload, "save_to_db")
    artifact_payload["artifact_path"] = artifact_path
    persist_artifact(job_id, "save_result", artifact_payload, "save_to_db")

    update_job(
        job_id,
        status="SUCCESS",
        progress=100,
        current_step="save_to_db",
        message="Workflow completed",
        result_path=artifact_path,
        error=None,
    )
    self.report(job_id, 100, "Workflow completed", status="SUCCESS")
    return artifact_payload
