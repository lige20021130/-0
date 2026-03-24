"""Ingestion 增强（解析器富化），不改变对外 API 语义。"""

from src.ingestion.parser_enrich import enrich_ingestion_result

__all__ = ["enrich_ingestion_result"]
