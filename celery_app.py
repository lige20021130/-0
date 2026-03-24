from __future__ import annotations

from celery import Celery, chain, chord

from src.config.settings import settings

broker_url = settings.celery_broker_url
result_backend = settings.celery_result_backend
if settings.celery_task_always_eager:
    broker_url = "memory://"
    result_backend = "cache+memory://"

celery_app = Celery(
    "nanozyme_agent",
    broker=broker_url,
    backend=result_backend,
    include=[
        "tasks.parse",
        "tasks.extract",
        "tasks.graph",
        "tasks.save",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=settings.celery_result_expires,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_time_limit=settings.celery_task_time_limit,
    task_soft_time_limit=settings.celery_task_soft_time_limit,
    task_default_queue=settings.celery_queue,
    task_default_exchange=settings.celery_queue,
    task_default_routing_key=settings.celery_queue,
    task_always_eager=settings.celery_task_always_eager,
    task_store_eager_result=True,
)


def build_extraction_workflow(job_id: str):
    from tasks.extract import extract_entities
    from tasks.graph import build_graph
    from tasks.parse import parse_pdf
    from tasks.save import save_to_db

    return chain(
        parse_pdf.si(job_id),
        extract_entities.si(job_id),
        chord((build_graph.si(job_id),), save_to_db.s(job_id)),
    )


def submit_extraction_workflow(job_id: str):
    return build_extraction_workflow(job_id).apply_async()
