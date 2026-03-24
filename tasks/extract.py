from __future__ import annotations

from loguru import logger

from celery_app import celery_app
from src.agents import text_mining_agent
from tasks.common import (
    PipelineTask,
    heuristic_extract_entities,
    load_artifact,
    load_job,
    persist_artifact,
)
from workflow_store import has_artifact, read_artifact


@celery_app.task(bind=True, base=PipelineTask, name="tasks.extract.extract_entities")
def extract_entities(self, job_id: str) -> dict:
    self.report(job_id, 35, "Extracting entities", status="STARTED")

    if has_artifact(job_id, "entities"):
        payload = read_artifact(job_id, "entities")
        self.report(job_id, 60, "Reused existing entity artifact", status="SUCCESS")
        return {"job_id": job_id, "artifact": "entities", "mode": payload.get("extraction_mode", "cached")}

    job = load_job(job_id)
    parsed = load_artifact(job_id, "parsed")
    sections = parsed.get("sections", {})
    abstract = sections.get("abstract", "")

    try:
        llm_result = text_mining_agent.run_text_mining(sections, abstract)
        if not isinstance(llm_result, dict) or "error" in llm_result:
            raise RuntimeError((llm_result or {}).get("error", "text mining returned no structured payload"))
        payload = {
            "paper": {
                "paper_id": job["paper_id"],
                "title": parsed.get("title"),
                "authors": [],
                "year": None,
                "journal": None,
                "doi": None,
                "abstract": abstract or None,
            },
            "nanozyme": llm_result.get("nanozyme", {}),
            "synthesis": llm_result.get("synthesis", {}),
            "kinetics": llm_result.get("kinetics", []),
            "application": llm_result.get("application", {}),
            "figures": parsed.get("figures", []),
            "overall_confidence": 0.9,
            "conflict_count": 0,
            "extraction_mode": "llm",
        }
    except Exception as exc:
        logger.warning(f"[CeleryExtract] Falling back to heuristic extraction: {exc}")
        payload = heuristic_extract_entities(parsed, job["paper_id"])

    persist_artifact(job_id, "entities", payload, "extract_entities")
    self.report(job_id, 60, f"Entities extracted via {payload.get('extraction_mode')}", status="SUCCESS")
    return {"job_id": job_id, "artifact": "entities", "mode": payload.get("extraction_mode")}
