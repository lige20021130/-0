from __future__ import annotations

from celery_app import celery_app
from tasks.common import PipelineTask, build_save_payload, load_artifact, load_job, merge_paper_graph, persist_artifact
from workflow_store import has_artifact, read_artifact


@celery_app.task(bind=True, base=PipelineTask, name="tasks.graph.build_graph")
def build_graph(self, job_id: str) -> dict:
    self.report(job_id, 75, "Building graph payload", status="STARTED")

    if has_artifact(job_id, "graph"):
        graph = read_artifact(job_id, "graph")
        self.report(job_id, 85, "Reused existing graph artifact", status="SUCCESS")
        return {"job_id": job_id, "node_count": len(graph.get("nodes", [])), "edge_count": len(graph.get("edges", []))}

    job = load_job(job_id)
    parsed = load_artifact(job_id, "parsed")
    entities = load_artifact(job_id, "entities")
    graph = merge_paper_graph(build_save_payload(job_id, parsed, entities, {}))
    graph["paper_id"] = job["paper_id"]

    persist_artifact(job_id, "graph", graph, "build_graph")
    self.report(job_id, 85, "Graph payload ready", status="SUCCESS")
    return {"job_id": job_id, "node_count": len(graph["nodes"]), "edge_count": len(graph["edges"])}
