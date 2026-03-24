"""
在 CrewAI ingestion 结果之上，可选叠加 `parse_pdf` 统一解析结果：
- 章节文本取较长者（有利于 text_mining）
- 为图表补充 caption（有利于 vision 步）

失败时静默回退，不中断主流水线。
"""
from __future__ import annotations

import os
from typing import Any

from loguru import logger


def _map_parser_section_to_crew_key(key: str) -> str:
    k = (key or "").lower()
    if "abstract" in k:
        return "abstract"
    if "intro" in k or "background" in k:
        return "introduction"
    if "method" in k or "synthes" in k or "experiment" in k or "material" in k:
        return "methods"
    if "result" in k or "character" in k or "kinetic" in k or "assay" in k:
        return "results"
    if "discuss" in k:
        return "discussion"
    if "conclusion" in k:
        return "conclusion"
    if "reference" in k:
        return "references"
    if "applica" in k:
        return "discussion"
    return "other"


def enrich_ingestion_result(pdf_path: str, base: dict[str, Any]) -> dict[str, Any]:
    """
    :param base: `run_ingestion` 解析后的 dict（含 sections、figures_extracted）
    :return: 原地增强后的 dict（并附加 parser_enrich 元数据）
    """
    try:
        from src.parsers import parse_pdf
    except ImportError as e:
        logger.warning(f"[parser_enrich] 跳过：无法导入 parse_pdf ({e})")
        return base

    preferred = os.getenv("PARSER_PREFERRED", "auto")
    if preferred not in ("auto", "pymupdf", "docling", "mineru"):
        preferred = "auto"

    try:
        doc = parse_pdf(pdf_path, preferred=preferred)
    except Exception as e:
        logger.warning(f"[parser_enrich] parse_pdf 失败，保持原 ingestion 结果: {e}")
        return base

    sections = dict(base.get("sections") or {})
    for raw_key, text in (doc.sections or {}).items():
        if not text or not str(text).strip():
            continue
        ck = _map_parser_section_to_crew_key(raw_key)
        prev = (sections.get(ck) or "").strip()
        new = str(text).strip()
        if len(new) > len(prev):
            sections[ck] = new[:8000]

    base["sections"] = sections

    figures = list(base.get("figures_extracted") or [])
    by_page: dict[int, list[Any]] = {}
    for pf in doc.figures or []:
        p = int(getattr(pf, "page", 0)) + 1
        by_page.setdefault(p, []).append(pf)

    for fig in figures:
        page = int(fig.get("page") or 0)
        cands = by_page.get(page) or []
        if not cands:
            continue
        cap = getattr(cands[0], "caption", None) or ""
        if cap and not fig.get("caption"):
            fig["caption"] = cap[:500]

    base["figures_extracted"] = figures
    base["parser_enrich"] = {
        "parser_used": doc.parser_used,
        "latency_ms": doc.latency_ms,
        "total_blocks": doc.total_blocks,
        "total_tables": doc.total_tables,
        "total_figures_doc": doc.total_figures,
        "fallback_chain": list(doc.fallback_chain or []),
    }
    logger.info(
        f"[parser_enrich] 已叠加解析: {doc.parser_used}, "
        f"blocks={doc.total_blocks}, tables={doc.total_tables}"
    )
    return base
