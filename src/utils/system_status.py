from __future__ import annotations

import asyncio
import socket
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.agents.database_agent import get_sqlite_conn, init_sqlite_tables
from src.api.model_manager import model_config_store, scan_local_model_runtimes, test_connection
from src.config.settings import settings
from src.utils.logger import LOG_DIR


def _now_iso() -> str:
    return datetime.now().isoformat()


def _build_check(
    name: str,
    label: str,
    status: str,
    reason: str,
    *,
    required: bool,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "status": status,
        "required": required,
        "reason": reason,
        "detail": detail or {},
    }


def _check_directory(name: str, label: str, path: Path, *, required: bool = True) -> dict[str, Any]:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".healthcheck.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return _build_check(
            name,
            label,
            "healthy",
            "目录可读写",
            required=required,
            detail={"path": str(path)},
        )
    except Exception as exc:
        return _build_check(
            name,
            label,
            "unhealthy",
            f"目录不可写: {exc}",
            required=required,
            detail={"path": str(path)},
        )


def _check_sqlite() -> dict[str, Any]:
    try:
        init_sqlite_tables()
        conn = get_sqlite_conn()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='papers'")
        table_exists = cursor.fetchone()[0] == 1
        conn.close()
        if not table_exists:
            return _build_check(
                "sqlite",
                "SQLite 数据库",
                "unhealthy",
                "papers 表缺失",
                required=True,
                detail={"path": str(settings.sqlite_path)},
            )
        return _build_check(
            "sqlite",
            "SQLite 数据库",
            "healthy",
            "数据库可访问",
            required=True,
            detail={"path": str(settings.sqlite_path)},
        )
    except Exception as exc:
        return _build_check(
            "sqlite",
            "SQLite 数据库",
            "unhealthy",
            f"数据库不可用: {exc}",
            required=True,
            detail={"path": str(settings.sqlite_path)},
        )


def _check_broker() -> dict[str, Any]:
    if settings.celery_task_always_eager:
        return _build_check(
            "celery_broker",
            "Celery Broker",
            "healthy",
            "当前为 eager 模式，不依赖外部 broker",
            required=False,
            detail={"url": settings.celery_broker_url},
        )

    parsed = urlparse(settings.celery_broker_url)
    host = parsed.hostname
    port = parsed.port or 6379
    if not host:
        return _build_check(
            "celery_broker",
            "Celery Broker",
            "degraded",
            "Broker URL 未配置主机",
            required=False,
            detail={"url": settings.celery_broker_url},
        )

    try:
        with socket.create_connection((host, port), timeout=1.5):
            pass
        return _build_check(
            "celery_broker",
            "Celery Broker",
            "healthy",
            "Broker 端口可达",
            required=False,
            detail={"url": settings.celery_broker_url},
        )
    except OSError as exc:
        return _build_check(
            "celery_broker",
            "Celery Broker",
            "degraded",
            f"Broker 不可达: {exc}",
            required=False,
            detail={"url": settings.celery_broker_url},
        )


def _model_connection_args(provider: str, config) -> tuple[str, str]:
    if provider == "openai":
        return config.openai_api_key, config.openai_base_url
    if provider == "anthropic":
        return config.anthropic_api_key, ""
    if provider == "zhipu":
        return config.zhipu_api_key, ""
    if provider == "ollama":
        return "", config.ollama_base_url
    if provider == "modelscope":
        return config.modelscope_api_key, config.modelscope_base_url
    if provider == "openai_compatible":
        return config.openai_compatible_api_key, config.openai_compatible_base_url
    if provider == "ollama_glmocr":
        return "", settings.glm_ocr_base_url
    return "", ""


async def _check_model_runtime(
    *,
    name: str,
    label: str,
    provider: str,
    model: str,
    required: bool,
) -> dict[str, Any]:
    if not provider or not model:
        return _build_check(
            name,
            label,
            "unhealthy",
            "未配置 provider 或 model",
            required=required,
            detail={"provider": provider, "model": model},
        )

    config = model_config_store.current()
    api_key, base_url = _model_connection_args(provider, config)

    try:
        result = await asyncio.wait_for(
            test_connection(provider=provider, model=model, api_key=api_key, base_url=base_url),
            timeout=12.0,
        )
    except asyncio.TimeoutError:
        result = {"ok": False, "latency_ms": 0, "message": "健康检查超时"}
    except Exception as exc:
        result = {"ok": False, "latency_ms": 0, "message": str(exc)}

    return _build_check(
        name,
        label,
        "healthy" if result.get("ok") else "unhealthy",
        result.get("message", "未知状态"),
        required=required,
        detail={
            "provider": provider,
            "model": model,
            "latency_ms": result.get("latency_ms", 0),
            "base_url": base_url,
        },
    )


async def collect_system_status() -> dict[str, Any]:
    checks: list[dict[str, Any]] = [
        _check_directory("raw_dir", "原始 PDF 目录", Path(settings.raw_path)),
        _check_directory("processed_dir", "处理结果目录", Path(settings.processed_path)),
        _check_directory("output_dir", "结构化导出目录", Path(settings.output_path)),
        _check_directory("artifact_dir", "任务产物目录", Path(settings.task_artifact_dir), required=False),
        _check_directory("log_dir", "日志目录", Path(LOG_DIR), required=False),
        _check_sqlite(),
        _check_broker(),
    ]

    config = model_config_store.current()
    llm_check, vision_check, local_runtimes = await asyncio.gather(
        _check_model_runtime(
            name="llm_runtime",
            label="主 LLM",
            provider=config.llm_provider,
            model=config.llm_model,
            required=True,
        ),
        _check_model_runtime(
            name="vision_runtime",
            label="视觉模型",
            provider=config.vision_model_provider,
            model=config.vision_model,
            required=True,
        ),
        scan_local_model_runtimes(),
    )
    checks.extend([llm_check, vision_check])

    failed_required = [check for check in checks if check["required"] and check["status"] == "unhealthy"]
    degraded = [
        check
        for check in checks
        if check["status"] == "degraded" or (not check["required"] and check["status"] == "unhealthy")
    ]

    if failed_required:
        status = "unhealthy"
        runnable = False
    elif degraded:
        status = "degraded"
        runnable = True
    else:
        status = "healthy"
        runnable = True

    issues = [check for check in checks if check["status"] != "healthy"]
    return {
        "status": status,
        "runnable": runnable,
        "checked_at": _now_iso(),
        "execution_mode": "in_process",
        "summary": (
            "系统可运行"
            if runnable and status == "healthy"
            else "系统可运行，但存在降级项"
            if runnable
            else "系统当前不满足运行条件"
        ),
        "checks": checks,
        "issues": issues,
        "active_models": {
            "llm": {"provider": config.llm_provider, "model": config.llm_model},
            "vision": {"provider": config.vision_model_provider, "model": config.vision_model},
        },
        "local_runtimes": {
            "count": len(local_runtimes),
            "items": local_runtimes,
        },
    }
