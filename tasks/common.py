from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from celery import Task
from loguru import logger

from src.config.settings import settings
from src.models.data_models import PaperExtraction
from workflow_store import (
    get_job,
    has_artifact,
    read_artifact,
    update_job,
    update_step,
    write_artifact,
)


class PipelineTask(Task):
    autoretry_for = (Exception,)
    retry_backoff = True
    retry_backoff_max = 300
    retry_jitter = True
    max_retries = settings.max_retries
    acks_late = True
    reject_on_worker_lost = True

    def _step_name(self) -> str:
        return self.name.rsplit(".", 1)[-1]

    def _job_id(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> str | None:
        candidate_args = list(args) + list(kwargs.values())
        for value in candidate_args:
            if isinstance(value, str):
                job = get_job(value)
                if job is not None:
                    return value
        return None

    def report(self, job_id: str, progress: int, message: str, status: str = "STARTED") -> None:
        step_name = self._step_name()
        job_status = status
        if status == "SUCCESS" and (step_name != "save_to_db" or progress < 100):
            job_status = "STARTED"
        update_step(
            job_id,
            step_name,
            status=status,
            progress=progress,
            retries=self.request.retries,
            message=message,
        )
        update_job(job_id, status=job_status, progress=progress, current_step=step_name, message=message)
        self.update_state(
            state="PROGRESS",
            meta={
                "job_id": job_id,
                "step": step_name,
                "progress": progress,
                "message": message,
                "retries": self.request.retries,
            },
        )

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        job_id = self._job_id(args, kwargs)
        if job_id:
            step_name = self._step_name()
            update_step(
                job_id,
                step_name,
                status="RETRY",
                retries=self.request.retries,
                message=str(exc),
            )
            update_job(job_id, status="RETRY", current_step=step_name, message=str(exc))
        super().on_retry(exc, task_id, args, kwargs, einfo)

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        job_id = self._job_id(args, kwargs)
        if job_id:
            step_name = self._step_name()
            update_step(
                job_id,
                step_name,
                status="FAILED",
                retries=self.request.retries,
                message=str(exc),
            )
            update_job(job_id, status="FAILED", current_step=step_name, error=str(exc), message=str(exc))
        super().on_failure(exc, task_id, args, kwargs, einfo)


def load_job(job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    if job is None:
        raise FileNotFoundError(f"Unknown job_id: {job_id}")
    return job


def load_artifact(job_id: str, artifact_name: str) -> Any:
    if not has_artifact(job_id, artifact_name):
        raise FileNotFoundError(f"Artifact {artifact_name} not found for job {job_id}")
    return read_artifact(job_id, artifact_name)


def persist_artifact(job_id: str, artifact_name: str, payload: Any, step_name: str) -> str:
    path = write_artifact(job_id, artifact_name, payload)
    update_step(job_id, step_name, artifact_path=path)
    return path


def first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


def heuristic_extract_entities(parsed: dict[str, Any], paper_id: str) -> dict[str, Any]:
    text_chunks = [parsed.get("sections", {}).get("abstract", "")]
    text_chunks.extend(parsed.get("sections", {}).values())
    corpus = "\n".join(chunk for chunk in text_chunks if chunk)

    nanozyme_match = re.search(
        r"\b(Fe3O4|CeO2|MnO2|Co3O4|CuO|AuNPs?|PtNPs?|ZnO|V2O5)\b",
        corpus,
        flags=re.IGNORECASE,
    )
    km_match = re.search(r"\bK[mM]\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*(mM|uM|μM)\b", corpus, flags=re.IGNORECASE)
    vmax_match = re.search(
        r"\bVmax\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-zμu/]+)\b",
        corpus,
        flags=re.IGNORECASE,
    )

    enzyme_mimicking: list[str] = []
    lowered = corpus.lower()
    if "peroxidase" in lowered:
        enzyme_mimicking.append("POD")
    if "catalase" in lowered:
        enzyme_mimicking.append("CAT")
    if "oxidase" in lowered:
        enzyme_mimicking.append("OXD")

    application_field = None
    detection_target = None
    if "biosensor" in lowered or "colorimetric" in lowered:
        application_field = "biosensor"
    if "h2o2" in lowered:
        detection_target = "H2O2"
    elif "glucose" in lowered:
        detection_target = "glucose"

    abstract = parsed.get("sections", {}).get("abstract", "")
    title = parsed.get("title") or Path(parsed["pdf_path"]).stem

    return {
        "paper": {
            "paper_id": paper_id,
            "title": title,
            "authors": [],
            "year": None,
            "journal": None,
            "doi": None,
            "abstract": abstract or None,
        },
        "nanozyme": {
            "nanozyme_type": nanozyme_match.group(1) if nanozyme_match else None,
            "composition": nanozyme_match.group(1) if nanozyme_match else None,
            "size_nm": None,
            "morphology": None,
        },
        "synthesis": {
            "method": "unknown",
            "precursors": [],
            "temperature_celsius": None,
            "reaction_time_h": None,
            "solvent": None,
        },
        "kinetics": [
            {
                "substrate": "TMB" if "tmb" in lowered else None,
                "km_mM": _normalize_km(km_match),
                "vmax_uM_s": float(vmax_match.group(1)) if vmax_match else None,
                "enzyme_mimicking": enzyme_mimicking[0] if enzyme_mimicking else None,
            }
        ] if km_match or vmax_match else [],
        "application": {
            "application_field": application_field,
            "detection_target": detection_target,
            "lod_nM": None,
            "linear_range": None,
            "sample_matrix": None,
            "in_vivo_vitro": None,
        },
        "figures": parsed.get("figures", []),
        "extraction_mode": "heuristic",
    }


def _normalize_km(km_match: re.Match[str] | None) -> float | None:
    if km_match is None:
        return None
    value = float(km_match.group(1))
    unit = km_match.group(2).lower().replace("μ", "u")
    if unit == "um":
        return value / 1000.0
    return value


def build_save_payload(job_id: str, parsed: dict[str, Any], entities: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    paper = entities.get("paper", {})
    return {
        "paper_id": paper.get("paper_id") or job_id,
        "title": paper.get("title"),
        "authors": paper.get("authors", []),
        "year": paper.get("year"),
        "journal": paper.get("journal"),
        "doi": paper.get("doi"),
        "pmid": paper.get("pmid"),
        "abstract": first_non_empty(paper.get("abstract"), parsed.get("sections", {}).get("abstract")),
        "pdf_path": parsed.get("pdf_path"),
        "source_url": paper.get("source_url"),
        "extraction_status": "done",
        "overall_confidence": entities.get("overall_confidence", 0.8),
        "conflict_count": entities.get("conflict_count", 0),
        "nanozyme": entities.get("nanozyme", {}),
        "synthesis": entities.get("synthesis", {}),
        "kinetics": entities.get("kinetics", []),
        "application": entities.get("application", {}),
        "figures": entities.get("figures", parsed.get("figures", [])),
        "graph": graph,
    }


def parse_to_payload(job_id: str, parsed: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "parser_used": parsed.get("parser_used"),
        "total_pages": parsed.get("total_pages"),
        "total_blocks": parsed.get("total_blocks"),
    }


def merge_paper_graph(paper_payload: dict[str, Any]) -> dict[str, Any]:
    paper_id = paper_payload["paper_id"]
    nodes = [
        {"id": f"paper:{paper_id}", "label": "Paper", "properties": {"title": paper_payload.get("title")}},
    ]
    edges: list[dict[str, Any]] = []

    nanozyme = paper_payload.get("nanozyme", {})
    nanozyme_type = nanozyme.get("nanozyme_type")
    if nanozyme_type:
        nodes.append({"id": f"nanozyme:{nanozyme_type}", "label": "Nanozyme", "properties": nanozyme})
        edges.append({"source": f"paper:{paper_id}", "target": f"nanozyme:{nanozyme_type}", "type": "DESCRIBES"})

    for index, kinetic in enumerate(paper_payload.get("kinetics", []), start=1):
        activity = kinetic.get("enzyme_mimicking")
        if not activity:
            continue
        node_id = f"activity:{paper_id}:{index}"
        nodes.append({"id": node_id, "label": "Activity", "properties": kinetic})
        edges.append({"source": f"paper:{paper_id}", "target": node_id, "type": "REPORTS"})
        if nanozyme_type:
            edges.append({"source": f"nanozyme:{nanozyme_type}", "target": node_id, "type": "SHOWS"})

    application = paper_payload.get("application", {})
    app_field = application.get("application_field")
    if app_field:
        app_node_id = f"application:{paper_id}"
        nodes.append({"id": app_node_id, "label": "Application", "properties": application})
        edges.append({"source": f"paper:{paper_id}", "target": app_node_id, "type": "APPLIES_TO"})

    return {"nodes": nodes, "edges": edges}
