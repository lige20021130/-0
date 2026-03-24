from __future__ import annotations

from celery_app import celery_app
from src.parsers import parse_pdf as run_parser
from tasks.common import PipelineTask, load_job, parse_to_payload, persist_artifact
from workflow_store import has_artifact, read_artifact, update_job


@celery_app.task(bind=True, base=PipelineTask, name="tasks.parse.parse_pdf")
def parse_pdf(self, job_id: str) -> dict:
    self.report(job_id, 5, "Parsing PDF structure", status="STARTED")

    if has_artifact(job_id, "parsed"):
        parsed = read_artifact(job_id, "parsed")
        self.report(job_id, 25, "Reused existing parsed artifact", status="SUCCESS")
        return parse_to_payload(job_id, parsed)

    job = load_job(job_id)
    parsed = run_parser(job["pdf_path"], preferred=job["requested_parser"])
    payload = {
        "job_id": job_id,
        "paper_id": job["paper_id"],
        "pdf_path": job["pdf_path"],
        "title": (parsed.metadata or {}).get("title") or job["paper_id"],
        "pdf_hash": parsed.pdf_hash,
        "parser_used": parsed.parser_used,
        "fallback_chain": parsed.fallback_chain,
        "total_pages": parsed.total_pages,
        "total_blocks": parsed.total_blocks,
        "total_tables": parsed.total_tables,
        "total_figures": parsed.total_figures,
        "sections": parsed.sections,
        "figures": [
            {
                "figure_id": figure.figure_id,
                "page": figure.page,
                "image_path": figure.image_path,
                "caption": figure.caption,
                "figure_type": figure.figure_type,
            }
            for figure in parsed.figures
        ],
        "metadata": parsed.metadata,
    }
    persist_artifact(job_id, "parsed", payload, "parse_pdf")
    update_job(job_id, parser_name=parsed.parser_used)
    self.report(job_id, 25, f"Parsed via {parsed.parser_used}", status="SUCCESS")
    return parse_to_payload(job_id, payload)
