"""
全生命周期日志系统
==================
覆盖系统从启动到运行到结束全流程：
- 按模块分文件输出（system/agent/api/pipeline/error）
- 内置性能计时器
- 结构化 JSON 错误日志
- 全局异常兜底捕获
- 日志查询 API
"""
import sys
import os
import json
import time
import traceback
import uuid
import functools
from pathlib import Path
from datetime import datetime
from typing import Optional, Any
from contextlib import contextmanager

from loguru import logger


# ═══════════════════════════════════════════════════════════════
#  日志目录
# ═══════════════════════════════════════════════════════════════

LOG_DIR = Path(__file__).parent.parent.parent / "logs"


def ensure_log_dir():
    LOG_DIR.mkdir(parents=True, exist_ok=True)


# ═══════════════════════════════════════════════════════════════
#  日志格式
# ═══════════════════════════════════════════════════════════════

# 控制台：彩色、紧凑
CONSOLE_FORMAT = (
    "<green>{time:HH:mm:ss.SSS}</green> | "
    "<level>{level: <7}</level> | "
    "<cyan>{module}</cyan>:<cyan>{function}</cyan> | "
    "<level>{message}</level>"
)

# 文件：完整、带追踪ID
FILE_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | "
    "{level: <7} | "
    "{module}:{function}:{line} | "
    "[{extra[trace_id]}] "
    "{message}"
)

# 错误文件：JSON 结构化
ERROR_FORMAT = (
    "{{"
    '"timestamp":"{time:YYYY-MM-DDTHH:mm:ss.SSSZ}",'
    '"level":"{level}",'
    '"module":"{module}",'
    '"function":"{function}",'
    '"line":{line},'
    '"trace_id":"{extra[trace_id]}",'
    '"message":"{message}",'
    '"exception":"{exception}"'
    "}}"
)


# ═══════════════════════════════════════════════════════════════
#  日志过滤器
# ═══════════════════════════════════════════════════════════════

def system_filter(record):
    """系统日志：启动/关闭/配置/数据库"""
    return record["extra"].get("category") == "system"

def agent_filter(record):
    """Agent 日志：各智能体执行过程"""
    return record["extra"].get("category") == "agent"

def api_filter(record):
    """API 日志：HTTP 请求/响应"""
    return record["extra"].get("category") == "api"

def pipeline_filter(record):
    """流水线日志：整体编排过程"""
    return record["extra"].get("category") == "pipeline"

def error_filter(record):
    """错误日志：ERROR 级别及以上"""
    return record["level"].no >= logger.level("ERROR").no


# ═══════════════════════════════════════════════════════════════
#  初始化
# ═══════════════════════════════════════════════════════════════

_initialized = False


def setup_logger(level: str = "DEBUG"):
    """
    初始化日志系统

    输出目标：
    - 控制台 (INFO+)
    - logs/system.log   — 启动/配置/数据库
    - logs/agent.log     — 各 Agent 执行
    - logs/api.log       — HTTP 请求
    - logs/pipeline.log  — 流水线编排
    - logs/error.log     — 所有错误（JSON格式）
    - logs/all.log       — 全量日志（DEBUG+）
    """
    global _initialized
    if _initialized:
        return
    _initialized = True

    ensure_log_dir()

    # 默认 trace_id
    logger.configure(extra={"trace_id": "-", "category": "general"})

    # 1) 移除默认 handler
    logger.remove()

    # 2) 控制台 — 彩色，INFO+
    logger.add(
        sys.stderr,
        level="INFO",
        format=CONSOLE_FORMAT,
        colorize=True,
        filter=lambda r: r["extra"].get("category") != "detail",
    )

    # 3) system.log — 启动/配置/数据库
    logger.add(
        LOG_DIR / "system.log",
        level="DEBUG",
        format=FILE_FORMAT,
        filter=system_filter,
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
    )

    # 4) agent.log — Agent 执行
    logger.add(
        LOG_DIR / "agent.log",
        level="DEBUG",
        format=FILE_FORMAT,
        filter=agent_filter,
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
    )

    # 5) api.log — HTTP 请求
    logger.add(
        LOG_DIR / "api.log",
        level="DEBUG",
        format=FILE_FORMAT,
        filter=api_filter,
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
    )

    # 6) pipeline.log — 流水线
    logger.add(
        LOG_DIR / "pipeline.log",
        level="DEBUG",
        format=FILE_FORMAT,
        filter=pipeline_filter,
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
    )

    # 7) error.log — 所有错误，JSON格式
    logger.add(
        LOG_DIR / "error.log",
        level="ERROR",
        format=ERROR_FORMAT,
        rotation="5 MB",
        retention="90 days",
        encoding="utf-8",
    )

    # 8) all.log — 全量归档
    logger.add(
        LOG_DIR / "all.log",
        level="DEBUG",
        format=FILE_FORMAT,
        rotation="50 MB",
        retention="60 days",
        encoding="utf-8",
    )

    return logger


# ═══════════════════════════════════════════════════════════════
#  辅助工具
# ═══════════════════════════════════════════════════════════════

class LogContext:
    """带 trace_id 的日志上下文，用于一条请求/流水线的全链路追踪"""

    def __init__(self, trace_id: Optional[str] = None, category: str = "general"):
        self.trace_id = trace_id or uuid.uuid4().hex[:12]
        self.category = category

    def bind(self):
        return logger.bind(trace_id=self.trace_id, category=self.category)

    @property
    def log(self):
        return self.bind()

    def __enter__(self):
        self.bind()
        return self

    def __exit__(self, *args):
        pass


# ─── 性能计时 ──────────────────────────────────────────────

class Timer:
    """轻量计时器，用于记录 Agent/API 耗时"""

    def __init__(self, name: str, trace_id: Optional[str] = None, category: str = "detail"):
        self.name = name
        self.trace_id = trace_id or "-"
        self.category = category
        self.start: float = 0
        self.elapsed: float = 0

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.elapsed = time.perf_counter() - self.start
        tag = "logger"
        if exc_type is None:
            logger.bind(trace_id=self.trace_id, category=self.category).info(
                f"[Timer] {self.name} completed in {self.elapsed:.3f}s"
            )
        else:
            logger.bind(trace_id=self.trace_id, category=self.category).error(
                f"[Timer] {self.name} FAILED after {self.elapsed:.3f}s: {exc_val}"
            )
        return False  # 不吞异常


# ─── 函数计时装饰器 ────────────────────────────────────────

def log_timing(category: str = "detail"):
    """装饰器：自动记录函数执行耗时"""
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            func_name = f"{func.__module__}.{func.__qualname__}"
            trace_id = kwargs.get("_trace_id", "-")
            with Timer(func_name, trace_id=trace_id, category=category):
                return func(*args, **kwargs)
        return wrapper
    return decorator


# ─── 全局异常兜底 ──────────────────────────────────────────

def install_exception_handler():
    """捕获未处理的异常，写入 error.log"""
    def handler(exc_type, exc_value, exc_tb):
        logger.bind(trace_id="unhandled", category="system").error(
            f"Unhandled exception: {exc_type.__name__}: {exc_value}\n"
            f"{''.join(traceback.format_exception(exc_type, exc_value, exc_tb))}"
        )
    sys.excepthook = handler


# ─── 日志读取器（供 API 查询） ──────────────────────────────

def read_logs(
    log_file: str = "all.log",
    lines: int = 100,
    level: Optional[str] = None,
    keyword: Optional[str] = None,
) -> list[dict]:
    """
    读取日志文件，支持过滤

    Args:
        log_file: 文件名 (system/agent/api/pipeline/error/all)
        lines: 读取最近 N 行
        level: 过滤级别 (INFO/WARNING/ERROR)
        keyword: 关键词搜索
    """
    path = LOG_DIR / log_file
    if not path.exists():
        return []

    all_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    # 取最后 N 行
    recent = all_lines[-lines:] if len(all_lines) > lines else all_lines

    results = []
    for line in reversed(recent):
        if level and level.upper() not in line.upper():
            continue
        if keyword and keyword.lower() not in line.lower():
            continue
        results.append({"line": line, "file": log_file})

    return results


def get_log_file_list() -> list[dict]:
    """获取所有日志文件信息"""
    if not LOG_DIR.exists():
        return []
    files = []
    for f in sorted(LOG_DIR.glob("*.log"), key=lambda x: x.stat().st_mtime, reverse=True):
        stat = f.stat()
        files.append({
            "name": f.name,
            "size_kb": round(stat.st_size / 1024, 1),
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        })
    return files


def clear_logs():
    """清空所有日志文件"""
    if not LOG_DIR.exists():
        return
    for f in LOG_DIR.glob("*.log"):
        f.write_text("", encoding="utf-8")
