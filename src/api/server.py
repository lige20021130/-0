"""
FastAPI 后端服务器
提供REST API和WebSocket接口：
- 文献上传和处理
- 流水线状态推送
- 数据查询和导出
- 技能管理
- 日志查询
- 模型管理（切换/测试/持久化）
"""
import sys
from pathlib import Path

# 将项目根目录加入 Python 模块搜索路径（支持 src/ 包导入）
_project_root = Path(__file__).parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from fastapi import FastAPI, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi import Request
from contextlib import asynccontextmanager
import shutil
import sqlite3
import time
import json
from typing import List, Optional
from urllib.parse import urlparse
from loguru import logger
from pydantic import BaseModel
from typing import Literal

from src.config.settings import settings
from src.orchestrator import orchestrator
from src.agents.database_agent import (
    query_papers_by_type, query_papers_by_activity, get_sqlite_conn
)
from src.api.model_manager import (
    model_config_store, PRESET_MODELS,
    discover_ollama_models, discover_openai_compatible_models,
    scan_local_model_runtimes, test_connection
)
from src.storage.canonical_store import load_latest_canonical_by_paper_id
from src.storage.review_store import get_review_task, list_review_tasks, resolve_review_task
from src.utils.structured_export import export_structured_dataset
from src.utils.system_status import collect_system_status
from scripts.run_direct_p0_smoke import run_direct_p0_smoke

# 初始化日志
from src.utils.logger import (
    setup_logger, LogContext, Timer,
    read_logs, get_log_file_list, clear_logs, LOG_DIR
)
setup_logger()

# 日志绑定
sys_log = logger.bind(trace_id="server", category="system")
api_log = logger.bind(trace_id="server", category="api")


class ResolveReviewRequest(BaseModel):
    reviewer: str = "human"
    decision: str = "confirm"
    final_value: str | float | None = None
    final_status: str | None = None
    note: str | None = None


class DirectP0SmokeRequest(BaseModel):
    pdf_path: str
    paper_id: str
    preferred_parser: Literal["auto", "pymupdf", "docling", "mineru"] = "auto"
    copy_mode: Literal["auto", "force", "off"] = "auto"
    mode: Literal["heuristic", "llm", "auto"] = "heuristic"


def _cors_allow_origins() -> List[str]:
    raw = (settings.cors_origins or "").strip()
    if raw == "*":
        return ["*"]
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return parts if parts else ["*"]


def _public_ws_base(request: Request) -> str:
    """根据请求构造 ws/wss 根地址，便于反向代理后前端仍能连对主机。"""
    host = request.headers.get("host")
    if not host:
        host = f"127.0.0.1:{settings.backend_port}"
    scheme = urlparse(str(request.url)).scheme
    ws_scheme = "wss" if scheme == "https" else "ws"
    return f"{ws_scheme}://{host}"


def _pipeline_ws_url(request: Request, pipeline_id: str) -> str:
    return f"{_public_ws_base(request)}/ws/pipeline/{pipeline_id}"


# ═══════════════════════════════════════════════════════════════
#  Lifespan: 应用启动/关闭（必须在 app 创建之前定义）
# ═══════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ──
    sys_log.info("FastAPI lifespan: 应用启动中...")

    with Timer("数据库初始化", trace_id="server", category="system"):
        from src.agents.database_agent import init_sqlite_tables
        init_sqlite_tables()
    sys_log.info("SQLite 数据库初始化完成")

    sys_log.info("FastAPI lifespan: 应用启动完成 ✓")
    yield

    # ── 关闭 ──
    sys_log.info("FastAPI lifespan: 应用关闭中...")
    sys_log.info("活跃流水线数量: {}".format(len(orchestrator.active_pipelines)))
    sys_log.info("FastAPI lifespan: 应用关闭完成 ✓")


app = FastAPI(
    title="纳米酶文献提取系统 API",
    description="基于 CrewAI 多智能体的纳米酶文献自动化提取系统",
    version="1.0.0",
    lifespan=lifespan
)

# CORS：默认仅允许前端开发端口；环境变量 CORS_ORIGINS=* 可放开（仅内网/调试）
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_allow_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ═══════════════════════════════════════════════════════════════
#  HTTP 请求日志中间件
# ═══════════════════════════════════════════════════════════════

@app.middleware("http")
async def http_logging_middleware(request: Request, call_next):
    """记录每个 HTTP 请求的完整生命周期"""
    start_time = time.perf_counter()
    method = request.method
    path = request.url.path
    trace_id = request.headers.get("x-trace-id", "-")[:12]

    # 跳过健康检查和静态资源
    if path in ("/docs", "/openapi.json", "/redoc") or path.startswith("/static"):
        return await call_next(request)

    log = logger.bind(trace_id=trace_id, category="api")
    log.info(f"→ {method} {path} [开始]")

    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - start_time

        status = response.status_code
        if status < 400:
            log.info(f"← {method} {path} {status} [{elapsed:.3f}s]")
        elif status < 500:
            log.warning(f"← {method} {path} {status} [{elapsed:.3f}s]")
        else:
            log.error(f"← {method} {path} {status} [{elapsed:.3f}s]")

        response.headers["X-Process-Time"] = f"{elapsed:.3f}"
        response.headers["X-Trace-Id"] = trace_id
        return response

    except Exception as e:
        elapsed = time.perf_counter() - start_time
        log.error(f"✗ {method} {path} [异常] {elapsed:.3f}s — {e}")
        raise





# ═══════════════════════════════════════════════════════════════
#  WebSocket 连接管理
# ═══════════════════════════════════════════════════════════════

@app.websocket("/ws/pipeline/{pipeline_id}")
async def websocket_endpoint(websocket: WebSocket, pipeline_id: str):
    """WebSocket：仅接收本 pipeline_id 的推送；连接后立即发送当前快照（若存在）。"""
    await websocket.accept()
    await orchestrator.register_client(websocket, pipeline_id)
    log = logger.bind(trace_id=pipeline_id[:12], category="api")
    log.info(f"WebSocket 连接建立: {pipeline_id}")
    if pipeline_id in orchestrator.active_pipelines:
        st = orchestrator.active_pipelines[pipeline_id]
        snap = json.dumps(
            {"type": "pipeline_update", "pipeline_id": pipeline_id, "data": st.model_dump()},
            default=str,
        )
        try:
            await websocket.send_text(snap)
        except Exception as e:
            log.warning(f"发送初始快照失败: {e}")
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await orchestrator.unregister_client(websocket, pipeline_id)
        log.info(f"WebSocket 断开: {pipeline_id}")
    except Exception as e:
        log.error(f"WebSocket 异常: {e}")
        await orchestrator.unregister_client(websocket, pipeline_id)


# ═══════════════════════════════════════════════════════════════
#  文献处理 API
# ═══════════════════════════════════════════════════════════════

@app.post("/api/v1/papers/upload")
async def upload_paper(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...)
):
    """上传PDF文献并自动启动处理流程（与 /process 共用同一 pipeline_id，避免 WebSocket 错位）"""
    log = logger.bind(trace_id="upload", category="api")
    log.info(f"文件上传开始: {file.filename} ({getattr(file, 'size', 'unknown')} bytes)")

    try:
        upload_dir = Path(settings.raw_path)
        upload_dir.mkdir(parents=True, exist_ok=True)
        file_path = upload_dir / file.filename

        with open(file_path, "wb") as f:
            shutil.copyfileobj(file.file, f)

        file_size = file_path.stat().st_size
        log.info(f"文件已保存: {file_path} ({file_size / 1024:.1f} KB)")

        paper_id = Path(file.filename).stem

        state = orchestrator.create_pipeline(paper_id)
        pipeline_id = state.pipeline_id
        background_tasks.add_task(
            _run_extraction_task, str(file_path), paper_id, pipeline_id
        )
        log.info(f"后台抽取任务已加入队列: paper_id={paper_id}, pipeline_id={pipeline_id}")

        return {
            "status": "uploaded",
            "paper_id": paper_id,
            "pipeline_id": pipeline_id,
            "file_path": str(file_path),
            "file_size_kb": round(file_size / 1024, 1),
            "ws_url": _pipeline_ws_url(request, pipeline_id),
            "message": "文件已上传，抽取流水线已在后台启动",
        }
    except Exception as e:
        log.error(f"上传失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/papers/process")
async def process_paper(
    request: Request,
    background_tasks: BackgroundTasks,
    paper_id: Optional[str] = None,
    pdf_path: Optional[str] = None
):
    """启动文献处理流水线"""
    log = logger.bind(trace_id=f"proc-{paper_id or 'unknown'}", category="api")
    log.info(f"处理请求: paper_id={paper_id}, pdf_path={pdf_path}")

    try:
        if not pdf_path:
            raw_dir = Path(settings.raw_path)
            pdfs = list(raw_dir.glob("*.pdf"))
            if not pdfs:
                log.warning("未找到 PDF 文件")
                raise HTTPException(status_code=404, detail="No PDF files found")
            pdf_path = str(pdfs[0])
            log.info(f"自动选择文件: {pdf_path}")

        if not paper_id:
            paper_id = Path(pdf_path).stem

        state = orchestrator.create_pipeline(paper_id)
        pipeline_id = state.pipeline_id
        log.info(f"流水线已创建: pipeline_id={pipeline_id}")

        background_tasks.add_task(
            _run_extraction_task, str(pdf_path), paper_id, pipeline_id
        )

        return {
            "status": "started",
            "pipeline_id": pipeline_id,
            "paper_id": paper_id,
            "ws_url": _pipeline_ws_url(request, pipeline_id),
        }
    except Exception as e:
        log.error(f"处理启动失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


async def _run_extraction_task(
    pdf_path: str, paper_id: str, pipeline_id: Optional[str] = None
):
    """后台执行抽取任务（pipeline_id 与 create_pipeline 一致时 WebSocket 才能收到更新）"""
    log = logger.bind(trace_id=paper_id[:12], category="pipeline")
    try:
        log.info(f"后台抽取任务开始: {pdf_path}, pipeline_id={pipeline_id}")
        await orchestrator.run_full_pipeline(pdf_path, paper_id, pipeline_id=pipeline_id)
        log.info(f"后台抽取任务完成: {paper_id}")
    except Exception as e:
        log.error(f"后台抽取失败: {e}")


@app.get("/api/v1/papers/{paper_id}")
async def get_paper(paper_id: str):
    """获取单篇文献的提取结果"""
    log = logger.bind(trace_id="query", category="api")
    try:
        conn = get_sqlite_conn()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM papers WHERE paper_id = ?", (paper_id,))
        paper = cursor.fetchone()
        conn.close()

        if not paper:
            log.warning(f"文献未找到: {paper_id}")
            raise HTTPException(status_code=404, detail="Paper not found")

        log.info(f"查询文献: {paper_id}")
        return {"data": dict(paper)}
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"查询失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/papers")
async def list_papers(
    skip: int = 0,
    limit: int = 50,
    year_filter: Optional[int] = None,
    nanozyme_type: Optional[str] = None
):
    """获取文献列表"""
    try:
        conn = get_sqlite_conn()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        query = """
            SELECT
                p.*,
                (
                    SELECT n.nanozyme_type
                    FROM nanozyme_data n
                    WHERE n.paper_id = p.paper_id
                    LIMIT 1
                ) AS nanozyme_type,
                (
                    SELECT n.size_nm
                    FROM nanozyme_data n
                    WHERE n.paper_id = p.paper_id
                    LIMIT 1
                ) AS size_nm,
                (
                    SELECT n.morphology
                    FROM nanozyme_data n
                    WHERE n.paper_id = p.paper_id
                    LIMIT 1
                ) AS morphology,
                (
                    SELECT a.application_field
                    FROM application_data a
                    WHERE a.paper_id = p.paper_id
                    LIMIT 1
                ) AS application_field,
                (
                    SELECT a.detection_target
                    FROM application_data a
                    WHERE a.paper_id = p.paper_id
                    LIMIT 1
                ) AS detection_target,
                (
                    SELECT GROUP_CONCAT(DISTINCT k.enzyme_mimicking)
                    FROM kinetics_data k
                    WHERE k.paper_id = p.paper_id
                ) AS enzyme_mimicking
            FROM papers p
            WHERE 1=1
        """
        params = []

        if year_filter:
            query += " AND p.year = ?"
            params.append(year_filter)
        if nanozyme_type:
            query += """
                AND EXISTS (
                    SELECT 1
                    FROM nanozyme_data n
                    WHERE n.paper_id = p.paper_id AND n.nanozyme_type = ?
                )
            """
            params.append(nanozyme_type)

        query += " ORDER BY p.year DESC LIMIT ? OFFSET ?"
        params.extend([limit, skip])
        cursor.execute(query, params)
        papers = [dict(row) for row in cursor.fetchall()]
        conn.close()

        return {"data": papers, "count": len(papers)}
    except Exception as e:
        logger.bind(trace_id="query", category="api").error(f"列表查询失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
#  数据查询 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/query/nanozyme-type/{type}")
async def query_by_nanozyme_type(type: str):
    """按纳米酶类型查询"""
    try:
        results = query_papers_by_type(type)
        return {"data": results, "count": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/query/activity/{activity}")
async def query_by_activity(activity: str):
    """按酶模拟活性查询"""
    try:
        results = query_papers_by_activity(activity)
        return {"data": results, "count": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
#  数据导出 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/export/excel")
async def export_excel():
    """导出所有数据为Excel"""
    log = logger.bind(trace_id="export", category="api")
    log.info("Excel 导出开始")
    try:
        import pandas as pd

        conn = get_sqlite_conn()
        output_path = Path(settings.output_path) / "nanozyme_data.xlsx"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with pd.ExcelWriter(output_path) as writer:
            papers_df = pd.read_sql_query("SELECT * FROM papers", conn)
            papers_df.to_excel(writer, sheet_name="Papers", index=False)

            try:
                kinetics_df = pd.read_sql_query("SELECT * FROM kinetics_data", conn)
                kinetics_df.to_excel(writer, sheet_name="Kinetics", index=False)
            except Exception:
                log.warning("kinetics_data 表不存在，跳过")

            nanozyme_df = pd.read_sql_query("SELECT * FROM nanozyme_data", conn)
            nanozyme_df.to_excel(writer, sheet_name="Nanozyme", index=False)

        conn.close()

        log.info(f"Excel 导出完成: {output_path}")
        return FileResponse(
            output_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename="nanozyme_data.xlsx"
        )
    except Exception as e:
        log.error(f"导出失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/export/csv")
async def export_csv():
    """导出结构化数据为 CSV"""
    log = logger.bind(trace_id="export", category="api")
    log.info("CSV 导出开始")
    try:
        export_result = export_structured_dataset()
        return FileResponse(
            export_result["csv_path"],
            media_type="text/csv",
            filename="nanozyme_structured_dataset.csv"
        )
    except Exception as e:
        log.error(f"CSV 导出失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/export/jsonl")
async def export_jsonl():
    """导出结构化数据为 JSONL"""
    log = logger.bind(trace_id="export", category="api")
    log.info("JSONL 导出开始")
    try:
        export_result = export_structured_dataset()
        return FileResponse(
            export_result["jsonl_path"],
            media_type="application/x-ndjson",
            filename="nanozyme_structured_dataset.jsonl"
        )
    except Exception as e:
        log.error(f"JSONL 导出失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════
#  技能管理 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/skills")
async def list_skills():
    """列出所有可用的智能体技能"""
    skills = [
        {
            "id": "ingestion",
            "name": "文档预处理智能体",
            "description": "解析PDF，识别文档结构，提取图表",
            "status": "active",
            "tools": ["PDFExtractTool", "MetadataExtractTool"],
            "model": settings.llm_model
        },
        {
            "id": "text_mining",
            "name": "文本挖掘智能体",
            "description": "从文本中提取纳米酶信息（材料、合成、动力学、应用）",
            "status": "active",
            "tools": ["NanozymeExtractTool", "SynthesisExtractTool", "KineticsExtractTool", "ApplicationExtractTool"],
            "model": settings.llm_model,
            "features": ["Few-Shot Prompting"]
        },
        {
            "id": "vision_analyst",
            "name": "视觉分析智能体",
            "description": "分析图表（电镜、动力学曲线、柱状图、机理图）",
            "status": "active",
            "tools": ["FigureTypeClassifier", "TEMAnalysis", "KineticsCurve", "BarChart", "SchematicCaption"],
            "model": settings.vision_model,
            "features": ["Multi-modal LLM"]
        },
        {
            "id": "validator_fusion",
            "name": "校验融合智能体",
            "description": "对比文本和视觉数据，检测冲突，融合生成结果",
            "status": "active",
            "tools": ["DataConflictDetector", "DataFusion"],
            "model": settings.llm_model
        },
        {
            "id": "database",
            "name": "知识库管理员",
            "description": "保存数据到SQLite和Neo4j知识图谱",
            "status": "active",
            "tools": ["SQLiteSave", "Neo4jGraph"],
            "databases": ["SQLite", "Neo4j (optional)"]
        }
    ]
    return {"skills": skills}


@app.get("/api/v1/skills/{skill_id}")
async def get_skill_detail(skill_id: str):
    """获取技能详情"""
    skills_map = {
        "ingestion": {
            "agent": "Ingestion Agent",
            "role": "文档预处理专家",
            "input": "PDF文件",
            "output": "结构化文本 + 图表列表",
            "tools": ["PyMuPDF", "LLM元数据提取"],
            "workflow": "1.提取文本 2.识别章节 3.提取图像"
        },
        "text_mining": {
            "agent": "Text Mining Agent",
            "role": "纳米酶信息提取专家",
            "input": "文献各节文本",
            "output": "材料/合成/动力学/应用数据",
            "tools": ["LLM + Few-Shot Prompting"],
            "extraction_fields": ["nanozyme_type", "size_nm", "morphology", "km_mM", "vmax", "enzyme_mimicking"]
        },
        "vision_analyst": {
            "agent": "Vision Analyst Agent",
            "role": "科学图表分析专家",
            "input": "图表图像",
            "output": "图表类型 + 提取数据",
            "supported_types": ["TEM/SEM", "Kinetics Curve", "Bar Chart", "Schematic"],
            "model": f"{settings.vision_model_provider}/{settings.vision_model}"
        },
        "validator_fusion": {
            "agent": "Validator & Fusion Agent",
            "role": "数据校验与融合专家",
            "input": "文本结果 + 视觉结果",
            "output": "融合数据 + 冲突报告",
            "rules": ["差异>30%标记冲突", "置信度优先"]
        },
        "database": {
            "agent": "Database Agent",
            "role": "知识库管理员",
            "input": "完整提取数据",
            "output": "数据库记录 + 知识图谱节点",
            "storage": ["SQLite", "Neo4j", "Elasticsearch"]
        }
    }

    if skill_id not in skills_map:
        raise HTTPException(status_code=404, detail="Skill not found")

    return {"skill": skills_map[skill_id]}


# ═══════════════════════════════════════════════════════════════
#  日志查询 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/logs/files")
async def list_log_files():
    """列出所有日志文件及其大小"""
    return {"files": get_log_file_list()}


@app.get("/api/v1/logs")
async def query_logs(
    log_file: str = Query(default="all.log", description="日志文件名: system/agent/api/pipeline/error/all"),
    lines: int = Query(default=100, ge=1, le=2000, description="读取最近N行"),
    level: Optional[str] = Query(default=None, description="过滤级别: INFO/WARNING/ERROR"),
    keyword: Optional[str] = Query(default=None, description="关键词搜索"),
):
    """查询日志内容"""
    log = logger.bind(trace_id="log-query", category="api")
    log.info(f"日志查询: file={log_file}, lines={lines}, level={level}, keyword={keyword}")

    results = read_logs(log_file=log_file, lines=lines, level=level, keyword=keyword)
    return {
        "log_file": log_file,
        "total_lines": len(results),
        "results": results
    }


@app.delete("/api/v1/logs")
async def reset_logs():
    """清空所有日志文件"""
    log = logger.bind(trace_id="log-reset", category="system")
    log.warning("正在清空所有日志文件...")
    clear_logs()
    log.info("日志已清空")
    return {"status": "ok", "message": "所有日志文件已清空"}


# ═══════════════════════════════════════════════════════════════
#  系统状态 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/health")
async def health_check():
    """健康检查"""
    return {
        "status": "healthy",
        "version": "1.0.0",
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "vision_model": f"{settings.vision_model_provider}/{settings.vision_model}",
        "pipeline": "orchestrator_v1",
        "ingestion_enrich_with_parser": settings.ingestion_enrich_with_parser,
    }


@app.get("/api/v1/system/status")
async def system_status():
    """绯荤粺杩愯鐘舵€佽嚜妫€"""
    return await collect_system_status()


@app.get("/api/v1/stats")
async def get_stats():
    """获取系统统计信息"""
    try:
        conn = get_sqlite_conn()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM papers")
        total_papers = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM nanozyme_data")
        total_nanozymes = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM kinetics_data")
        total_kinetics = cursor.fetchone()[0]

        by_year = []
        by_type = []

        try:
            cursor.execute("""
                SELECT year, COUNT(*) as count FROM papers
                GROUP BY year ORDER BY year DESC LIMIT 10
            """)
            by_year = [{"year": r[0], "count": r[1]} for r in cursor.fetchall()]
        except Exception:
            pass

        try:
            cursor.execute("""
                SELECT nanozyme_type, COUNT(*) as count FROM nanozyme_data
                GROUP BY nanozyme_type ORDER BY count DESC LIMIT 10
            """)
            by_type = [{"type": r[0], "count": r[1]} for r in cursor.fetchall()]
        except Exception:
            pass

        conn.close()

        return {
            "total_papers": total_papers,
            "total_nanozymes": total_nanozymes,
            "total_kinetics": total_kinetics,
            "by_year": by_year,
            "by_type": by_type
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))




# ═══════════════════════════════════════════════════════════════
#  模型管理 API
# ═══════════════════════════════════════════════════════════════

@app.get("/api/v1/papers/{paper_id}/canonical")
async def get_paper_canonical(paper_id: str):
    try:
        conn = get_sqlite_conn()
        try:
            doc = load_latest_canonical_by_paper_id(paper_id, conn)
        finally:
            conn.close()
        if not doc:
            raise HTTPException(status_code=404, detail="Canonical document not found")
        return {"data": doc.model_dump()}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/reviews")
async def reviews(state: Optional[str] = None):
    try:
        conn = get_sqlite_conn()
        try:
            rows = list_review_tasks(conn, state=state)
        finally:
            conn.close()
        return {"data": rows, "count": len(rows)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/reviews/{review_task_id}")
async def review_detail(review_task_id: str):
    try:
        conn = get_sqlite_conn()
        try:
            row = get_review_task(conn, review_task_id)
        finally:
            conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Review task not found")
        return {"data": row}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/reviews/{review_task_id}/resolve")
async def review_resolve(review_task_id: str, req: ResolveReviewRequest):
    try:
        conn = get_sqlite_conn()
        try:
            row = get_review_task(conn, review_task_id)
            if not row:
                raise HTTPException(status_code=404, detail="Review task not found")
            resolve_review_task(conn, review_task_id, req.model_dump())
        finally:
            conn.close()
        return {"status": "ok", "review_task_id": review_task_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/p0/smoke-direct")
async def p0_smoke_direct(req: DirectP0SmokeRequest):
    try:
        summary = run_direct_p0_smoke(
            pdf_path=req.pdf_path,
            paper_id=req.paper_id,
            preferred_parser=req.preferred_parser,
            copy_mode=req.copy_mode,
            mode=req.mode,
        )
        return {
            "run_id": summary["run_id"],
            "paper_id": summary["paper_id"],
            "final_status": summary["final_status"],
            "requested_mode": summary["requested_mode"],
            "effective_mode": summary["effective_mode"],
            "canonical_saved": summary["canonical_saved"],
            "legacy_exported": summary["legacy_exported"],
            "review_task_count": summary["review_task_count"],
            "run_summary_path": str(Path("artifacts") / "runs" / summary["run_id"] / "run_summary.json"),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class SwitchLLMRequest(BaseModel):
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    persist: bool = True

class SwitchVisionRequest(BaseModel):
    provider: str
    model: str
    persist: bool = True

class UpdateApiKeyRequest(BaseModel):
    provider: str
    api_key: str
    persist: bool = True

class TestConnectionRequest(BaseModel):
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""


@app.get("/api/v1/models/current")
async def get_current_model_config():
    """获取当前运行时模型配置"""
    cfg = model_config_store.current_dict()
    # 脱敏显示 API Key
    for key_field in ("openai_api_key", "anthropic_api_key", "zhipu_api_key"):
        val = cfg.get(key_field, "")
        if val and not val.startswith("sk-your") and not val.startswith("your-"):
            cfg[key_field] = val[:8] + "****" + val[-4:] if len(val) > 12 else "****"
    return {"config": cfg}


@app.get("/api/v1/models/presets")
async def get_model_presets():
    """获取预设模型列表（云端 + 本地）"""
    presets = dict(PRESET_MODELS)
    # 动态发现 Ollama 模型
    ollama_url = model_config_store.current().ollama_base_url
    ollama_models = await discover_ollama_models(ollama_url)
    presets["ollama"]["models"] = ollama_models
    openai_compatible_url = model_config_store.current().openai_compatible_base_url
    openai_compatible_key = model_config_store.current().openai_compatible_api_key
    presets["openai_compatible"]["models"] = await discover_openai_compatible_models(
        openai_compatible_url,
        openai_compatible_key,
    )
    presets["local_runtimes"] = await scan_local_model_runtimes()
    return {"presets": presets}


@app.get("/api/v1/models/ollama")
async def list_ollama_models():
    """实时获取 Ollama 已安装模型列表"""
    ollama_url = model_config_store.current().ollama_base_url
    models = await discover_ollama_models(ollama_url)
    return {
        "ollama_url": ollama_url,
        "models": models,
        "count": len(models)
    }


@app.get("/api/v1/models/local-runtimes")
async def list_local_runtimes():
    """扫描常见本地模型运行时"""
    runtimes = await scan_local_model_runtimes()
    return {"runtimes": runtimes, "count": len(runtimes)}


@app.post("/api/v1/models/switch/llm")
async def switch_llm_model(req: SwitchLLMRequest):
    """切换主 LLM 模型（热切换，无需重启）"""
    log = logger.bind(trace_id="model-switch", category="system")
    log.info(f"切换 LLM: {req.provider}/{req.model}")
    try:
        model_config_store.switch_llm(
            provider=req.provider,
            model=req.model,
            api_key=req.api_key,
            base_url=req.base_url,
            persist=req.persist,
        )
        return {
            "status": "ok",
            "message": f"LLM 已切换为 {req.provider}/{req.model}",
            "provider": req.provider,
            "model": req.model,
            "persisted": req.persist,
        }
    except Exception as e:
        log.error(f"LLM 切换失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/models/switch/vision")
async def switch_vision_model(req: SwitchVisionRequest):
    """切换视觉模型（热切换，无需重启）"""
    log = logger.bind(trace_id="model-switch", category="system")
    log.info(f"切换视觉模型: {req.provider}/{req.model}")
    try:
        model_config_store.switch_vision(
            provider=req.provider,
            model=req.model,
            persist=req.persist,
        )
        return {
            "status": "ok",
            "message": f"视觉模型已切换为 {req.provider}/{req.model}",
            "provider": req.provider,
            "model": req.model,
            "persisted": req.persist,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/models/apikey")
async def update_api_key(req: UpdateApiKeyRequest):
    """更新 API Key"""
    log = logger.bind(trace_id="model-key", category="system")
    log.info(f"更新 {req.provider} API Key")
    try:
        model_config_store.update_api_key(
            provider=req.provider,
            api_key=req.api_key,
            persist=req.persist,
        )
        return {"status": "ok", "message": f"{req.provider} API Key 已更新"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/models/test")
async def test_model_connection(req: TestConnectionRequest):
    """测试指定模型的连通性"""
    log = logger.bind(trace_id="model-test", category="system")
    log.info(f"测试连接: {req.provider}/{req.model}")
    result = await test_connection(
        provider=req.provider,
        model=req.model,
        api_key=req.api_key,
        base_url=req.base_url,
    )
    return result


# ═══════════════════════════════════════════════════════════════
#  启动入口
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "src.api.server:app",
        host="0.0.0.0",
        port=settings.backend_port,
        reload=True
    )
