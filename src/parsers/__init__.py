"""
解析器模块

入口：
    from src.parsers import parse_pdf, create_parser, ParsedDocument

路由策略：
    parse_pdf("/path/to.pdf", preferred="auto")
    → 优先 Docling（如果可用），否则 PyMuPDF，MinerU 作为 fallback

Route A: PyMuPDF — 普通数字版 PDF 快速通道
Route B: Docling  — 多栏/表格/公式密集科技文献
Route C: MinerU   — 扫描版/复杂科技文献
"""

from src.parsers.parser_adapter import (
    parse_pdf,
    create_parser,
    ParsedDocument,
    ParsedBlock,
    ParsedFigure,
    BaseParser,
    PyMuPDFParser,
    DoclingParser,
    MinerUParser,
)

__all__ = [
    "parse_pdf",
    "create_parser",
    "ParsedDocument",
    "ParsedBlock",
    "ParsedFigure",
    "BaseParser",
    "PyMuPDFParser",
    "DoclingParser",
    "MinerUParser",
]
