"""
Pipeline orchestrator.

Default HTTP requests still enter here. P0 switches the extraction core to:
ingestion -> evidence-first extraction -> canonical save -> legacy export.
Vision and coarse fusion remain as compatibility stages but are skipped.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from src.agents import database_agent, ingestion_agent
from src.config.settings import settings
from src.models.data_models import AgentRunState, AgentStatus, PaperExtraction, PipelineState
from src.parsers import parse_pdf
from src.pipeline.extraction_core import run_extraction_core
from src.storage.canonical_store import save_canonical_document
from src.storage.legacy_export import append_structured_record_from_canonical, export_canonical_to_legacy
from src.storage.review_store import create_review_tasks_for_document
from src.utils.logger import Timer


class Orchestrator:
    PIPELINE_STEPS = [
        ("ingestion", "文档预处理"),
        ("text_mining", "证据优先抽取"),
        ("vision_analyst", "图像步骤(兼容保留)"),
        ("validator_fusion", "字段验证"),
        ("database", "数据存储"),
    ]

    def __init__(self):
        self.active_pipelines: Dict[str, PipelineState] = {}
        self._ws_by_pipeline: Dict[str, List[Any]] = {}
        self._pipeline_semaphore = asyncio.Semaphore(max(1, settings.max_concurrent_papers))

    async def register_client(self, websocket: Any, pipeline_id: str) -> None:
        self._ws_by_pipeline.setdefault(pipeline_id, []).append(websocket)

    async def unregister_client(self, websocket: Any, pipeline_id: str) -> None:
        clients = self._ws_by_pipeline.get(pipeline_id)
        if clients and websocket in clients:
            clients.remove(websocket)
        if clients is not None and not clients:
            self._ws_by_pipeline.pop(pipeline_id, None)

    async def broadcast_state(self, pipeline_id: str):
        if pipeline_id not in self.active_pipelines:
            return
        state = self.active_pipelines[pipeline_id]
        message = json.dumps(
            {
                "type": "pipeline_update",
                "pipeline_id": pipeline_id,
                "data": state.model_dump(),
            },
            default=str,
        )
        disconnected = []
        for client in list(self._ws_by_pipeline.get(pipeline_id, [])):
            try:
                await client.send_text(message)
            except Exception:
                disconnected.append(client)
        for client in disconnected:
            await self.unregister_client(client, pipeline_id)

    async def update_agent_state(
        self,
        pipeline_id: str,
        agent_name: str,
        status: AgentStatus,
        message: Optional[str] = None,
        progress: int = 0,
        skill_used: Optional[str] = None,
    ):
        if pipeline_id not in self.active_pipelines:
            return
        pipeline = self.active_pipelines[pipeline_id]
        if agent_name not in pipeline.agents:
            pipeline.agents[agent_name] = AgentRunState(agent_name=agent_name, status=status)
        agent_state = pipeline.agents[agent_name]
        agent_state.status = status
        agent_state.message = message
        agent_state.progress = progress
        agent_state.skill_used = skill_used
        if status == AgentStatus.RUNNING and agent_state.started_at is None:
            agent_state.started_at = datetime.now()
        elif status in [AgentStatus.DONE, AgentStatus.ERROR]:
            agent_state.finished_at = datetime.now()

        total = len(pipeline.agents)
        completed = sum(1 for item in pipeline.agents.values() if item.status == AgentStatus.DONE)
        if status == AgentStatus.ERROR:
            pipeline.overall_status = AgentStatus.ERROR
        elif completed == total:
            pipeline.overall_status = AgentStatus.DONE
        await self.broadcast_state(pipeline_id)

    def create_pipeline(self, paper_id: str, paper_data: Optional[PaperExtraction] = None) -> PipelineState:
        pipeline_id = f"{paper_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        state = PipelineState(
            pipeline_id=pipeline_id,
            paper_id=paper_id,
            agents={name: AgentRunState(agent_name=name) for name, _ in self.PIPELINE_STEPS},
        )
        self.active_pipelines[pipeline_id] = state
        return state

    async def run_full_pipeline(
        self,
        pdf_path: str,
        paper_id: Optional[str] = None,
        pipeline_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        async with self._pipeline_semaphore:
            return await self._run_full_pipeline_impl(pdf_path, paper_id, pipeline_id)

    async def _run_full_pipeline_impl(
        self,
        pdf_path: str,
        paper_id: Optional[str] = None,
        pipeline_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        pdf_path = Path(pdf_path)
        if not paper_id:
            paper_id = pdf_path.stem

        if pipeline_id:
            if pipeline_id not in self.active_pipelines:
                raise ValueError(f"Invalid pipeline_id: {pipeline_id}")
            state = self.active_pipelines[pipeline_id]
            if state.paper_id != paper_id:
                paper_id = state.paper_id
        else:
            state = self.create_pipeline(paper_id)

        log = logger.bind(trace_id=state.pipeline_id[:12], category="pipeline")
        paper_data = PaperExtraction(paper_id=paper_id, pdf_path=str(pdf_path))
        await self.broadcast_state(state.pipeline_id)

        try:
            step_name = "ingestion"
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.RUNNING,
                message="正在解析 PDF 和基础元数据",
                progress=10,
            )
            with Timer(step_name, trace_id=state.pipeline_id[:12], category="agent"):
                ingestion_result = ingestion_agent.run_ingestion(str(pdf_path), paper_data)
            if "error" in ingestion_result:
                raise Exception(f"Ingestion failed: {ingestion_result['error']}")
            if settings.ingestion_enrich_with_parser:
                try:
                    from src.ingestion.parser_enrich import enrich_ingestion_result

                    ingestion_result = enrich_ingestion_result(str(pdf_path), ingestion_result)
                except Exception as ex:
                    log.warning(f"parser enrich skipped: {ex}")

            paper_data.title = ingestion_result.get("title")
            paper_data.authors = ingestion_result.get("authors", [])
            paper_data.year = ingestion_result.get("year")
            paper_data.journal = ingestion_result.get("journal")
            paper_data.doi = ingestion_result.get("doi")
            paper_data.pmid = ingestion_result.get("pmid")
            paper_data.abstract = ingestion_result.get("abstract")
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.DONE,
                message="文档解析完成",
                progress=20,
            )

            step_name = "text_mining"
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.RUNNING,
                message="正在执行 evidence-first 抽取",
                progress=30,
            )
            parser_preferred = ingestion_result.get("parser_enrich", {}).get("parser_used") or "auto"
            if parser_preferred not in {"auto", "pymupdf", "docling", "mineru"}:
                parser_preferred = "auto"
            with Timer(step_name, trace_id=state.pipeline_id[:12], category="agent"):
                parsed_doc = parse_pdf(str(pdf_path), preferred=parser_preferred)
                canonical_doc = run_extraction_core(
                    paper_id=paper_id,
                    parsed_doc=parsed_doc,
                    parser_name=parsed_doc.parser_used,
                )

            canonical_doc.paper.title = paper_data.title
            canonical_doc.paper.authors = paper_data.authors
            canonical_doc.paper.year = paper_data.year
            canonical_doc.paper.journal = paper_data.journal
            canonical_doc.paper.doi = paper_data.doi
            canonical_doc.paper.pmid = paper_data.pmid
            canonical_doc.paper.abstract = paper_data.abstract
            canonical_doc.paper.pdf_path = str(pdf_path)

            if canonical_doc.entities:
                paper_data.nanozyme_type = canonical_doc.entities[0].nanozyme_type.value
                paper_data.nanozyme_name = canonical_doc.entities[0].nanozyme_type.value
            if canonical_doc.activities:
                paper_data.substrate = canonical_doc.activities[0].substrate.value
                if canonical_doc.activities[0].enzyme_mimicking.value:
                    paper_data.enzyme_activities = [canonical_doc.activities[0].enzyme_mimicking.value]
            if canonical_doc.kinetics:
                paper_data.km_value = canonical_doc.kinetics[0].km.value
                paper_data.km_unit = canonical_doc.kinetics[0].km.canonical_unit or canonical_doc.kinetics[0].km.raw_unit
                paper_data.vmax_value = canonical_doc.kinetics[0].vmax.value
                paper_data.vmax_unit = canonical_doc.kinetics[0].vmax.raw_unit
            paper_data.conflict_count = sum(
                1 for item in canonical_doc.verifications if item.assigned_status.name == "CONFLICTED"
            )
            paper_data.overall_confidence = max(
                [item.confidence for item in [
                    canonical_doc.entities[0].nanozyme_type if canonical_doc.entities else None,
                    canonical_doc.activities[0].enzyme_mimicking if canonical_doc.activities else None,
                    canonical_doc.kinetics[0].km if canonical_doc.kinetics else None,
                    canonical_doc.kinetics[0].vmax if canonical_doc.kinetics else None,
                ] if item is not None] or [0.0]
            )
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.DONE,
                message="evidence-first 抽取完成",
                progress=50,
                skill_used="retrieval + verifier",
            )

            step_name = "vision_analyst"
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.RUNNING,
                message="P0 跳过图像抽取",
                progress=60,
            )
            paper_data.figures = []
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.DONE,
                message="图像抽取已跳过",
                progress=80,
                skill_used="skipped_p0",
            )

            step_name = "validator_fusion"
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.RUNNING,
                message="P0 使用 minimal verifier",
                progress=85,
            )
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.DONE,
                message=f"字段验证完成，冲突数 {paper_data.conflict_count}",
                progress=90,
            )

            step_name = "database"
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.RUNNING,
                message="正在保存 canonical 与兼容表",
                progress=95,
            )
            with Timer(step_name, trace_id=state.pipeline_id[:12], category="agent"):
                database_agent.init_sqlite_tables()
                conn = database_agent.get_sqlite_conn()
                try:
                    save_canonical_document(canonical_doc, conn)
                    db_result = export_canonical_to_legacy(canonical_doc, conn)
                    if "error" not in db_result:
                        append_structured_record_from_canonical(canonical_doc, conn)
                        review_ids = create_review_tasks_for_document(canonical_doc, conn)
                        canonical_doc.review_refs = [
                            {"review_task_id": review_id, "field_name": "pending", "state": "pending"}
                            for review_id in review_ids
                        ]
                        save_canonical_document(canonical_doc, conn)
                        paper_data.db_saved = True
                finally:
                    conn.close()
            await self.update_agent_state(
                state.pipeline_id,
                step_name,
                AgentStatus.DONE,
                message="数据已保存" if paper_data.db_saved else "保存失败",
                progress=100,
            )

            paper_data.extraction_status = AgentStatus.DONE
            paper_data.updated_at = datetime.now()
            return paper_data.model_dump()
        except Exception as e:
            logger.bind(trace_id=state.pipeline_id[:12], category="pipeline").error(f"pipeline failed: {e}")
            paper_data.extraction_status = AgentStatus.ERROR
            paper_data.extraction_notes = str(e)
            pipeline = self.active_pipelines.get(state.pipeline_id)
            if pipeline:
                pipeline.overall_status = AgentStatus.ERROR
            await self.broadcast_state(state.pipeline_id)
            return paper_data.model_dump()


orchestrator = Orchestrator()
