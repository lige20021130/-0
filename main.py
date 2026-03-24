from __future__ import annotations

from pathlib import Path
from typing import Literal

import uvicorn
from celery.result import AsyncResult
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from celery_app import celery_app, submit_extraction_workflow
from src.config.settings import settings
from workflow_store import create_job, get_job, init_job_store, set_root_task_id

app = FastAPI(
    title="nanozyme-agent task api",
    version="2.0.0",
    description="API layer for Celery-based distributed extraction workflows.",
)


class ExtractRequest(BaseModel):
    pdf_path: str = Field(description="Absolute or workspace-relative path to the PDF file")
    paper_id: str | None = Field(default=None, description="Stable paper identifier; defaults to file stem")
    parser: Literal["auto", "pymupdf", "docling", "mineru"] = "auto"


@app.on_event("startup")
def on_startup() -> None:
    init_job_store()


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "broker": settings.celery_broker_url,
        "result_backend": settings.celery_result_backend,
        "task_always_eager": settings.celery_task_always_eager,
    }


@app.post("/extract")
def extract(request: ExtractRequest) -> dict:
    pdf_path = Path(request.pdf_path)
    if not pdf_path.is_absolute():
        pdf_path = Path(settings.work_dir).resolve() / pdf_path
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF not found: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF inputs are supported")

    job = create_job(
        pdf_path=str(pdf_path),
        paper_id=request.paper_id,
        requested_parser=request.parser,
    )
    async_result = submit_extraction_workflow(job["job_id"])
    set_root_task_id(job["job_id"], async_result.id)

    return {
        "task_id": job["job_id"],
        "celery_root_id": async_result.id,
        "status": "QUEUED",
        "progress": 0,
        "workflow": {
            "canvas": "chain(parse_pdf, extract_entities, chord([build_graph], save_to_db))",
            "steps": ["parse_pdf", "extract_entities", "build_graph", "save_to_db"],
        },
    }


@app.get("/task/{task_id}")
def get_task(task_id: str) -> dict:
    job = get_job(task_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown task_id: {task_id}")

    celery_status = None
    if job.get("celery_root_id"):
        celery_status = AsyncResult(job["celery_root_id"], app=celery_app).status

    return {
        "task_id": task_id,
        "status": job["status"],
        "progress": job["progress"],
        "current_step": job["current_step"],
        "message": job["message"],
        "error": job["error"],
        "paper_id": job["paper_id"],
        "pdf_path": job["pdf_path"],
        "parser_name": job["parser_name"],
        "celery_root_id": job["celery_root_id"],
        "celery_status": celery_status,
        "result_path": job["result_path"],
        "steps": job["steps"],
        "workflow": job["workflow"],
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=settings.backend_port, reload=True)
