"""
可观测性模块

功能：
- OpenTelemetry traces / metrics / logs 统一接入
- Langfuse LLM tracing（prompt / response / token / latency / cost）
- 每次抽取 run 的完整调用链路记录
- 用于：vibecoding debug / benchmark / 误差分析 / 论文素材

日志字段规范（每次抽取记录）：
  trace_id, run_id, paper_id, pdf_hash, page_no, block_id,
  skill_name, model_alias, provider_model, prompt_version,
  schema_version, latency_ms, cost_usd, confidence, error_code,
  fallback_from, fallback_to
"""

from __future__ import annotations

import hashlib
import os
import time
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional
from dataclasses import dataclass, field, asdict
from contextvars import ContextVar
from functools import wraps
from loguru import logger


# ─── Context 变量（trace 传播）─────────────────────────────────

_current_trace_id: ContextVar[str] = ContextVar("trace_id", default="")
_current_run_id: ContextVar[str] = ContextVar("run_id", default="")
_current_paper_id: ContextVar[str] = ContextVar("paper_id", default="")


def set_trace_context(trace_id: str, run_id: str = "", paper_id: str = "") -> None:
    _current_trace_id.set(trace_id)
    _current_run_id.set(run_id)
    _current_paper_id.set(paper_id)


def get_trace_context() -> dict[str, str]:
    return {
        "trace_id": _current_trace_id.get(),
        "run_id": _current_run_id.get(),
        "paper_id": _current_paper_id.get(),
    }


# ─── 核心 Trace Record ────────────────────────────────────────

@dataclass
class TraceRecord:
    trace_id: str = ""
    run_id: str = ""
    paper_id: str = ""

    operation: str = ""
    skill_name: Optional[str] = None
    model_alias: Optional[str] = None
    provider_model: Optional[str] = None
    parser_name: Optional[str] = None

    page_no: Optional[int] = None
    block_id: Optional[str] = None
    pdf_hash: Optional[str] = None

    prompt_version: Optional[str] = None
    schema_version: str = "1.0.0"
    pipeline_version: str = "1.0.0"

    latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0

    confidence: float = 0.0
    fields_extracted: int = 0
    evidence_count: int = 0

    error_code: Optional[str] = None
    error_message: Optional[str] = None
    fallback_from: Optional[str] = None
    fallback_to: Optional[str] = None

    started_at: datetime = field(default_factory=datetime.now)
    finished_at: Optional[datetime] = None

    def __post_init__(self):
        ctx = get_trace_context()
        if not self.trace_id:
            self.trace_id = ctx.get("trace_id", "")
        if not self.run_id:
            self.run_id = ctx.get("run_id", "")
        if not self.paper_id:
            self.paper_id = ctx.get("paper_id", "")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["started_at"] = self.started_at.isoformat() if self.started_at else None
        d["finished_at"] = self.finished_at.isoformat() if self.finished_at else None
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, default=str)


# ─── 内存 trace store ─────────────────────────────────────────

_trace_store: list[TraceRecord] = []


def record_trace(record: TraceRecord) -> None:
    _trace_store.append(record)
    if len(_trace_store) > 10000:
        _trace_store[:] = _trace_store[-5000:]

    log = logger.bind(
        trace_id=record.trace_id,
        category="trace",
        operation=record.operation,
    )
    log_level = "error" if record.error_code else "info"
    getattr(log, log_level)(
        f"[{record.operation}] model={record.provider_model or record.parser_name} "
        f"latency={record.latency_ms}ms cost=${record.cost_usd:.6f} "
        f"tokens={record.tokens_in}+{record.tokens_out} "
        f"conf={record.confidence:.2f} "
        f"error={record.error_code or 'none'}"
    )


def get_traces(
    paper_id: Optional[str] = None,
    run_id: Optional[str] = None,
    operation: Optional[str] = None,
    limit: int = 100,
) -> list[TraceRecord]:
    results = _trace_store
    if paper_id:
        results = [r for r in results if r.paper_id == paper_id]
    if run_id:
        results = [r for r in results if r.run_id == run_id]
    if operation:
        results = [r for r in results if r.operation == operation]
    return results[-limit:]


def get_trace_summary(paper_id: str) -> dict[str, Any]:
    traces = get_traces(paper_id=paper_id)
    if not traces:
        return {}

    llm_traces = [t for t in traces if t.operation == "llm.call"]
    total_tokens_in = sum(t.tokens_in for t in llm_traces)
    total_tokens_out = sum(t.tokens_out for t in llm_traces)
    total_cost = sum(t.cost_usd for t in llm_traces)
    total_latency = sum(t.latency_ms for t in llm_traces)
    total_errors = sum(1 for t in traces if t.error_code)

    return {
        "paper_id": paper_id,
        "total_calls": len(traces),
        "llm_calls": len(llm_traces),
        "total_tokens_in": total_tokens_in,
        "total_tokens_out": total_tokens_out,
        "total_cost_usd": round(total_cost, 6),
        "total_latency_ms": total_latency,
        "error_count": total_errors,
        "error_rate": round(total_errors / max(len(traces), 1), 4),
        "avg_confidence": round(sum(t.confidence for t in traces) / max(len(traces), 1), 4),
    }


# ─── Langfuse 集成 ────────────────────────────────────────────

_langfuse_handler = None


def _init_langfuse():
    global _langfuse_handler
    if _langfuse_handler is not None:
        return _langfuse_handler

    langfuse_key = os.getenv("LANGFUSE_SECRET_KEY") or os.getenv("LANGFUSE_PUBLIC_KEY")
    if not langfuse_key:
        logger.info("[Observability] Langfuse API Key 未配置，跳过 Langfuse 集成")
        return None

    try:
        from langfuse import Langfuse
        langfuse = Langfuse()
        langfuse.health_check()
        _langfuse_handler = langfuse
        logger.info("[Observability] Langfuse 连接成功")
        return _langfuse_handler
    except ImportError:
        logger.warning("[Observability] Langfuse 未安装")
        return None
    except Exception as e:
        logger.warning(f"[Observability] Langfuse 连接失败: {e}")
        return None


def log_llm_call(
    messages: list[dict],
    model: str,
    response_content: str,
    latency_ms: int,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_usd: float = 0.0,
    error: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    record = TraceRecord(
        operation="llm.call",
        provider_model=model,
        latency_ms=latency_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        error_code=error,
        **(metadata or {})
    )
    if error:
        record.error_message = error
    record_trace(record)

    lf = _init_langfuse()
    if lf:
        try:
            lf.generation(
                name=(metadata or {}).get("skill_name", "llm.call"),
                model=model,
                input=messages,
                output=response_content[:500] if response_content else None,
                latency=latency_ms / 1000.0,
                usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
                cost=cost_usd,
                metadata=metadata or {},
            )
        except Exception as e:
            logger.warning(f"[Langfuse] 记录 LLM call 失败: {e}")


def log_parser_call(
    parser_name: str,
    page_count: int,
    block_count: int,
    latency_ms: int,
    error: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    record = TraceRecord(
        operation="parser.call",
        parser_name=parser_name,
        latency_ms=latency_ms,
        error_code=error,
        fields_extracted=block_count,
        **(metadata or {})
    )
    record_trace(record)


def log_skill_call(
    skill_name: str,
    fields_extracted: int,
    evidence_count: int,
    confidence: float,
    latency_ms: int,
    cost_usd: float = 0.0,
    error: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    record = TraceRecord(
        operation="skill.call",
        skill_name=skill_name,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        confidence=confidence,
        fields_extracted=fields_extracted,
        evidence_count=evidence_count,
        error_code=error,
        **(metadata or {})
    )
    record_trace(record)


def log_db_write(
    table: str,
    row_count: int,
    latency_ms: int,
    error: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    record = TraceRecord(
        operation="db.write",
        latency_ms=latency_ms,
        fields_extracted=row_count,
        error_code=error,
        **(metadata or {})
    )
    record_trace(record)


# ─── OpenTelemetry ────────────────────────────────────────────

_otel_tracer = None


def _init_otel():
    global _otel_tracer
    if _otel_tracer is not None:
        return _otel_tracer

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
        from opentelemetry.sdk.resources import Resource

        resource = Resource.create({"service.name": "nanozyme-agent"})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _otel_tracer = trace.get_tracer("nanozyme-agent")
        logger.info("[Observability] OpenTelemetry 已初始化")
        return _otel_tracer
    except ImportError:
        logger.warning("[Observability] OpenTelemetry 未安装，跳过 OTel 集成")
        return None
    except Exception as e:
        logger.warning(f"[Observability] OpenTelemetry 初始化失败: {e}")
        return None


class otel_span:
    """OpenTelemetry span 上下文管理器"""
    def __init__(self, name: str, attributes: Optional[dict[str, Any]] = None):
        self.name = name
        self.attributes = attributes
        self._span = None

    def __enter__(self):
        tracer = _init_otel()
        if tracer:
            ctx = get_trace_context()
            attrs = {**(self.attributes or {}), **ctx}
            self._span = tracer.start_span(self.name, attributes=attrs)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._span:
            if exc_type:
                self._span.record_exception(exc_val)
                self._span.set_status(1, str(exc_val))
            self._span.end()
        return False


# ─── Benchmark 报告 ───────────────────────────────────────────

def generate_benchmark_report(paper_id: str) -> dict[str, Any]:
    summary = get_trace_summary(paper_id)
    traces = get_traces(paper_id=paper_id)

    error_types: dict[str, int] = {}
    fallback_stats: dict[str, int] = {}
    skill_stats: dict[str, dict[str, Any]] = {}

    for t in traces:
        if t.error_code:
            error_types[t.error_code] = error_types.get(t.error_code, 0) + 1
        if t.fallback_from:
            key = f"{t.fallback_from} -> {t.fallback_to}"
            fallback_stats[key] = fallback_stats.get(key, 0) + 1
        if t.skill_name:
            if t.skill_name not in skill_stats:
                skill_stats[t.skill_name] = {"count": 0, "total_latency": 0, "total_cost": 0.0, "errors": 0}
            s = skill_stats[t.skill_name]
            s["count"] += 1
            s["total_latency"] += t.latency_ms
            s["total_cost"] += t.cost_usd
            s["errors"] += 1 if t.error_code else 0

    for skill_name, s in skill_stats.items():
        s["avg_latency_ms"] = round(s["total_latency"] / max(s["count"], 1))
        s["avg_cost"] = round(s["total_cost"] / max(s["count"], 1), 6)

    return {
        "paper_id": paper_id,
        "generated_at": datetime.now().isoformat(),
        "summary": summary,
        "error_breakdown": error_types,
        "fallback_stats": fallback_stats,
        "skill_stats": skill_stats,
        "total_traces": len(traces),
    }
