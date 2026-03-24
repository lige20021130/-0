"""
多解析器适配层

支持三种解析通道（按规划书 Route A/B/C）：
  Route A: PyMuPDF — 普通数字版 PDF 快速通道（已实现）
  Route B: Docling — 多栏/表格/公式密集的主力解析器
  Route C: MinerU  — 扫描版/乱码/复杂科技文献 fallback
  Route D: Mistral OCR API — 云端疑难文档补刀（可选）

设计原则：
  - Parser-first, LLM-second
  - 先由解析器做候选召回，再把高价值块发给 LLM
  - 统一 ParsedDocument 接口，各解析器输出格式一致
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

from loguru import logger


# ─── 统一解析结果 ─────────────────────────────────────────────

@dataclass
class ParsedBlock:
    """统一候选块"""
    block_id: str
    page: int
    block_type: Literal["paragraph", "table", "figure_caption", "figure_image", "heading", "list"]
    content: str
    bbox: Optional[tuple[float, float, float, float]] = None
    table_html: Optional[str] = None   # Docling 产出的 HTML 表格
    confidence: float = 1.0
    parser: str = "pymupdf"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedFigure:
    """解析出的图表"""
    figure_id: str
    page: int
    image_path: Optional[str]
    caption: str
    bbox: Optional[tuple[float, float, float, float]] = None
    figure_type: Optional[str] = None
    parser: str = "pymupdf"


@dataclass
class ParsedDocument:
    """
    统一文档解析结果

    所有解析器输出必须转成这个格式，
    确保后续 pipeline 对解析器无感知。
    """
    pdf_path: str
    pdf_hash: str
    parser_used: str
    total_pages: int
    total_blocks: int
    total_tables: int
    total_figures: int

    # 主要内容
    blocks: list[ParsedBlock] = field(default_factory=list)
    figures: list[ParsedFigure] = field(default_factory=list)

    # 按 section 分组（如果解析器支持）
    sections: dict[str, str] = field(default_factory=dict)

    # 原始元数据（各解析器特有信息）
    metadata: dict[str, Any] = field(default_factory=dict)

    # 性能
    latency_ms: int = 0
    error: Optional[str] = None

    # 回退链（记录用过的解析器）
    fallback_chain: list[str] = field(default_factory=list)


# ─── 解析器基类 ────────────────────────────────────────────────

class BaseParser:
    """解析器基类"""

    name: str = "base"

    def parse(self, pdf_path: str) -> ParsedDocument:
        raise NotImplementedError

    def can_parse(self, pdf_path: str) -> bool:
        """判断这个解析器是否能处理此 PDF"""
        return False


# ─── Route A: PyMuPDF 解析器 ─────────────────────────────────

class PyMuPDFParser(BaseParser):
    """
    PyMuPDF 快速解析器

    适用：普通数字版 PDF
    优点：高性能、无外部依赖、page.find_tables() 支持高精度表检测
    缺点：不擅长扫描版、复杂表格、公式
    """
    name = "pymupdf"

    def can_parse(self, pdf_path: str) -> bool:
        return Path(pdf_path).exists()

    def parse(self, pdf_path: str) -> ParsedDocument:
        import fitz
        start = time.time()

        blocks: list[ParsedBlock] = []
        figures: list[ParsedFigure] = []
        sections: dict[str, str] = {}
        current_section = "abstract"
        total_tables = 0

        doc = fitz.open(pdf_path)
        page_count = doc.page_count
        for page_num, page in enumerate(doc):
            # ── 文本块 ──
            text_blocks = page.get_text("blocks")
            for b in text_blocks:
                x0, y0, x1, y1, text, *_ = b
                text = text.strip()
                if not text or len(text) < 10:
                    continue

                block_type = self._classify_block(text)
                if self._is_heading(text):
                    current_section = self._normalize_section(text)

                block_id = f"p{page_num}_b{len(blocks)}"
                blocks.append(ParsedBlock(
                    block_id=block_id,
                    page=page_num,
                    block_type=block_type,
                    content=text,
                    bbox=(x0, y0, x1, y1),
                    confidence=0.95,
                    parser="pymupdf",
                ))

                sections.setdefault(current_section, "")
                sections[current_section] += text + "\n"

            # ── 表格检测 ──
            try:
                tables = page.find_tables()
                for t_idx, table in enumerate(tables):
                    table_html = None
                    try:
                        table_html = table.to_html()
                    except Exception:
                        pass

                    table_content = self._extract_table_text(table)
                    block_id = f"p{page_num}_t{t_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type="table",
                        content=table_content[:3000],
                        table_html=table_html,
                        bbox=tuple(table.bbox) if hasattr(table, "bbox") else None,
                        confidence=0.9,
                        parser="pymupdf",
                    ))
                    total_tables += 1
            except Exception:
                pass

            # ── 图表提取 ──
            try:
                image_list = page.get_images(full=True)
                for img_idx, img in enumerate(image_list):
                    try:
                        xref = img[0]
                        base_image = page.parent.extract_image(xref)
                        img_bytes = base_image.get("image")
                        ext = base_image.get("ext", "png")
                        if not img_bytes:
                            continue

                        img_path = Path(pdf_path).parent / f"_fig_{page_num}_{img_idx}.{ext}"
                        img_path.write_bytes(img_bytes)

                        rects = page.get_image_rects(xref)
                        bbox = tuple(rects[0]) if rects else None
                        caption_text = self._find_nearby_caption(page, bbox)

                        block_id = f"p{page_num}_f{img_idx}"
                        caption_block = ParsedBlock(
                            block_id=block_id,
                            page=page_num,
                            block_type="figure_caption",
                            content=caption_text or "",
                            bbox=bbox,
                            confidence=0.85,
                            parser="pymupdf",
                        )
                        blocks.append(caption_block)

                        figures.append(ParsedFigure(
                            figure_id=block_id,
                            page=page_num,
                            image_path=str(img_path),
                            caption=caption_text or "",
                            bbox=bbox,
                            parser="pymupdf",
                        ))
                    except Exception:
                        continue
            except Exception:
                pass

        doc.close()

        # PDF hash
        with open(pdf_path, "rb") as f:
            import hashlib
            pdf_hash = hashlib.sha256(f.read()).hexdigest()[:16]

        return ParsedDocument(
            pdf_path=pdf_path,
            pdf_hash=pdf_hash,
            parser_used="pymupdf",
            total_pages=page_count,
            total_blocks=len(blocks),
            total_tables=total_tables,
            total_figures=len(figures),
            blocks=blocks,
            figures=figures,
            sections=sections,
            metadata={"pages": page_count},
            latency_ms=int((time.time() - start) * 1000),
        )

    def _is_heading(self, text: str) -> bool:
        if not text:
            return False
        text = text.strip()
        import re
        if re.match(r"^\d+\.?\s+[A-Z]", text) and len(text) < 80:
            return True
        if re.match(r"^(Introduction|Materials|Methods|Results|Discussion|Conclusion|References|Synthesis|Characterization|Kinetics|Activity|Experimental)", text, re.I):
            return True
        if text.isupper() and 5 < len(text) < 60:
            return True
        return False

    def _normalize_section(self, text: str) -> str:
        text = text.strip().lower()
        import re
        section_match = re.match(r"\d+\.?\s*(.*)", text)
        if section_match:
            text = section_match.group(1).strip().lower()
        if any(k in text for k in ["introduction", "abstract"]):
            return "abstract"
        if any(k in text for k in ["synthes", "preparat", "method", "experiment"]):
            return "synthesis"
        if any(k in text for k in ["character", "tem", "sem", "xrd", "ftir", "raman"]):
            return "characterization"
        if any(k in text for k in ["kinetic", "michaelis", "lineweaver", "vmax", "km"]):
            return "kinetics"
        if any(k in text for k in ["assay", "activity", "peroxidase", "catalase"]):
            return "assay"
        if any(k in text for k in ["applica", "biosensor", "detect"]):
            return "application"
        return "other"

    def _classify_block(self, text: str) -> str:
        if self._is_heading(text):
            return "heading"
        if len(text) < 200 and text.endswith(":"):
            return "heading"
        return "paragraph"

    def _extract_table_text(self, table) -> str:
        try:
            rows = []
            for row in table.extract():
                rows.append(" | ".join(str(cell).strip() if cell else "" for cell in row))
            return "\n".join(rows)
        except Exception:
            return ""

    def _find_nearby_caption(self, page, bbox: Optional[tuple], max_dist: float = 50) -> str:
        try:
            if bbox is None:
                return ""
            text_blocks = page.get_text("blocks")
            for block in text_blocks:
                x0, y0, x1, y1, text, *_ = block
                if y1 < bbox[1] and bbox[1] - y1 < max_dist:
                    return text.strip()[:300]
            return ""
        except Exception:
            return ""


# ─── Route B: Docling 解析器 ─────────────────────────────────

class DoclingParser(BaseParser):
    """
    Docling 解析器

    适用：多栏/表格/公式密集的科技文献
    优点：高级 PDF 理解，layout/table/formula/image classification 统一
    缺点：需要安装 docling 依赖
    """
    name = "docling"

    def can_parse(self, pdf_path: str) -> bool:
        try:
            import docling
            return True
        except ImportError:
            return False

    def parse(self, pdf_path: str) -> ParsedDocument:
        start = time.time()
        logger.info("[Parser] 使用 Docling 解析")

        try:
            from docling.document_converter import DocumentConverter, PdfFormatOption
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions

            # Docling 2.x 不再需要显式指定 backend，内部自动选择
            pipeline_options = PdfPipelineOptions()
            pipeline_options.do_ocr = False
            pipeline_options.do_table_structure = True

            converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)},
            )

            result = converter.convert(pdf_path)
            doc = result.document

            blocks: list[ParsedBlock] = []
            figures: list[ParsedFigure] = []
            sections: dict[str, str] = {}
            current_section = "abstract"
            total_tables = 0

            if hasattr(doc, "texts") and hasattr(doc, "tables") and hasattr(doc, "pictures"):
                page_count = self._docling_page_count(doc.pages)

                for b_idx, item in enumerate(doc.texts):
                    elem = item.model_dump()
                    text = (elem.get("text") or "").strip()
                    if not text or len(text) < 10:
                        continue

                    page_num = self._docling_page_num(elem)
                    block_type = self._classify_block_docling(elem)
                    if self._is_heading(text):
                        current_section = self._normalize_section(text)

                    block_id = f"d{page_num}_b{b_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type=block_type,
                        content=text,
                        bbox=self._docling_bbox(elem),
                        confidence=0.95,
                        parser="docling",
                        metadata={"docling_index": b_idx, "label": elem.get("label")},
                    ))
                    sections.setdefault(current_section, "")
                    sections[current_section] += text + "\n"

                for t_idx, table_item in enumerate(doc.tables):
                    elem = table_item.model_dump()
                    page_num = self._docling_page_num(elem)
                    table_html = self._docling_table_html(table_item)
                    table_text = self._docling_table_text(table_item)
                    block_id = f"d{page_num}_t{t_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type="table",
                        content=table_text[:3000],
                        table_html=table_html,
                        bbox=self._docling_bbox(elem),
                        confidence=0.9,
                        parser="docling",
                        metadata={"table_index": t_idx},
                    ))
                    total_tables += 1

                for img_idx, picture_item in enumerate(doc.pictures):
                    elem = picture_item.model_dump()
                    page_num = self._docling_page_num(elem)
                    caption_text = self._docling_caption_text(picture_item)
                    block_id = f"d{page_num}_f{img_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type="figure_caption",
                        content=caption_text,
                        bbox=self._docling_bbox(elem),
                        confidence=0.85,
                        parser="docling",
                    ))
                    figures.append(ParsedFigure(
                        figure_id=block_id,
                        page=page_num,
                        image_path=None,
                        caption=caption_text,
                        bbox=self._docling_bbox(elem),
                        parser="docling",
                    ))

                with open(pdf_path, "rb") as f:
                    import hashlib
                    pdf_hash = hashlib.sha256(f.read()).hexdigest()[:16]

                return ParsedDocument(
                    pdf_path=pdf_path,
                    pdf_hash=pdf_hash,
                    parser_used="docling",
                    total_pages=page_count,
                    total_blocks=len(blocks),
                    total_tables=total_tables,
                    total_figures=len(figures),
                    blocks=blocks,
                    figures=figures,
                    sections=sections,
                    metadata={"docling_version": "2.x", "pages": page_count},
                    latency_ms=int((time.time() - start) * 1000),
                )

            for page_num, page in enumerate(doc.pages):
                page_data = page.export_to_dict()

                # 文本块
                for b_idx, elem in enumerate(page_data.get("texts", [])):
                    text = elem.get("text", "").strip()
                    if not text or len(text) < 10:
                        continue

                    block_type = self._classify_block_docling(elem)
                    if self._is_heading(text):
                        current_section = self._normalize_section(text)

                    block_id = f"d{page_num}_{b_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type=block_type,
                        content=text,
                        confidence=0.95,
                        parser="docling",
                        metadata={"docling_index": b_idx},
                    ))
                    sections.setdefault(current_section, "")
                    sections[current_section] += text + "\n"

                # 表格
                for t_idx, table_elem in enumerate(page_data.get("tables", [])):
                    table_html = table_elem.get("html", "") or ""
                    table_text = self._html_to_text(table_html)
                    block_id = f"d{page_num}_t{t_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type="table",
                        content=table_text[:3000],
                        table_html=table_html,
                        confidence=0.9,
                        parser="docling",
                        metadata={"table_index": t_idx},
                    ))
                    total_tables += 1

                # 图像
                for img_idx, img_elem in enumerate(page_data.get("images", [])):
                    img_path = img_elem.get("path", "")
                    caption_text = img_elem.get("caption", "") or ""
                    block_id = f"d{page_num}_f{img_idx}"
                    blocks.append(ParsedBlock(
                        block_id=block_id,
                        page=page_num,
                        block_type="figure_caption",
                        content=caption_text,
                        confidence=0.85,
                        parser="docling",
                    ))
                    figures.append(ParsedFigure(
                        figure_id=block_id,
                        page=page_num,
                        image_path=img_path,
                        caption=caption_text,
                        parser="docling",
                    ))

            with open(pdf_path, "rb") as f:
                import hashlib
                pdf_hash = hashlib.sha256(f.read()).hexdigest()[:16]

            return ParsedDocument(
                pdf_path=pdf_path,
                pdf_hash=pdf_hash,
                parser_used="docling",
                total_pages=len(doc.pages),
                total_blocks=len(blocks),
                total_tables=total_tables,
                total_figures=len(figures),
                blocks=blocks,
                figures=figures,
                sections=sections,
                metadata={"docling_version": "2.x"},
                latency_ms=int((time.time() - start) * 1000),
            )

        except ImportError:
            logger.warning("[Parser] Docling 未安装，回退到 PyMuPDF")
            fallback = PyMuPDFParser()
            doc = fallback.parse(pdf_path)
            doc.fallback_chain = ["docling_missing", "pymupdf"]
            return doc
        except Exception as e:
            logger.error(f"[Parser] Docling 解析失败: {e}，回退到 PyMuPDF")
            fallback = PyMuPDFParser()
            doc = fallback.parse(pdf_path)
            doc.fallback_chain = ["docling_error", "pymupdf"]
            doc.metadata["docling_error"] = str(e)
            return doc

    def _is_heading(self, text: str) -> bool:
        import re
        if not text:
            return False
        text = text.strip()
        if re.match(r"^\d+\.?\s+[A-Z]", text) and len(text) < 80:
            return True
        if re.match(r"^(Introduction|Materials|Methods|Results|Discussion|Conclusion|References|Synthesis|Characterization|Kinetics|Activity)", text, re.I):
            return True
        return False

    def _normalize_section(self, text: str) -> str:
        text = text.strip().lower()
        if any(k in text for k in ["introduction", "abstract"]):
            return "abstract"
        if any(k in text for k in ["synthes", "preparat", "method", "experiment"]):
            return "synthesis"
        if any(k in text for k in ["character", "tem", "sem", "xrd", "ftir"]):
            return "characterization"
        if any(k in text for k in ["kinetic", "michaelis", "lineweaver", "km", "vmax"]):
            return "kinetics"
        if any(k in text for k in ["assay", "activity", "peroxidase", "catalase"]):
            return "assay"
        return "other"

    def _classify_block_docling(self, elem: dict) -> str:
        label = elem.get("label", "")
        if label in ("section_header", "title", "page_header"):
            return "heading"
        if label in ("table"):
            return "table"
        return "paragraph"

    def _html_to_text(self, html: str) -> str:
        import re
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    def _docling_page_count(self, pages: Any) -> int:
        if isinstance(pages, Mapping):
            return len(pages)
        try:
            return len(pages)
        except TypeError:
            return 0

    def _docling_page_num(self, elem: dict[str, Any]) -> int:
        prov = elem.get("prov") or []
        if prov:
            page_no = prov[0].get("page_no", 1)
            return max(int(page_no) - 1, 0)
        return 0

    def _docling_bbox(self, elem: dict[str, Any]) -> Optional[tuple[float, float, float, float]]:
        prov = elem.get("prov") or []
        if not prov:
            return None
        bbox = prov[0].get("bbox") or {}
        try:
            return (bbox["l"], bbox["t"], bbox["r"], bbox["b"])
        except KeyError:
            return None

    def _docling_table_html(self, table_item: Any) -> str:
        try:
            return table_item.export_to_html() or ""
        except Exception:
            return ""

    def _docling_table_text(self, table_item: Any) -> str:
        try:
            return self._html_to_text(table_item.export_to_html() or "")
        except Exception:
            data = table_item.model_dump().get("data", {})
            rows = []
            for row in data.get("grid", []):
                rows.append(" | ".join((cell or {}).get("text", "").strip() for cell in row))
            return "\n".join(rows).strip()

    def _docling_caption_text(self, picture_item: Any) -> str:
        try:
            caption = picture_item.caption_text(document=None)
            if caption:
                return caption
        except Exception:
            pass
        dumped = picture_item.model_dump()
        captions = dumped.get("captions") or []
        if captions:
            return " ".join(str(c) for c in captions)
        return ""


# ─── Route C: MinerU 解析器 ─────────────────────────────────

class MinerUParser(BaseParser):
    """
    MinerU 解析器

    适用：扫描版、复杂科技文献、公式/表格保真
    优点：109 种语言 OCR，公式 LaTeX，表格 HTML，自动检测扫描/乱码 PDF
    缺点：速度较慢，依赖较重
    """
    name = "mineru"

    def can_parse(self, pdf_path: str) -> bool:
        try:
            import magicpdf
            return True
        except ImportError:
            return False

    def parse(self, pdf_path: str) -> ParsedDocument:
        start = time.time()
        logger.info("[Parser] 使用 MinerU 解析")

        try:
            import magicpdf.data.get_model_list as get_model_list
            import magicpdf.pipeline as pipeline

            # MinerU pipeline
            pdf_converter = pipeline.PdfPipeline(pdf_path)
            result = pdf_converter.run()

            blocks: list[ParsedBlock] = []
            figures: list[ParsedFigure] = []
            sections: dict[str, str] = {}
            current_section = "abstract"
            total_tables = 0

            for page_num, page_content in enumerate(result.get("pages", [])):
                page_blocks = page_content.get("blocks", [])

                for b_idx, block in enumerate(page_blocks):
                    block_type = block.get("type", "text")
                    text = block.get("text", "").strip()

                    if not text or len(text) < 10:
                        continue

                    block_id = f"m{page_num}_{b_idx}"

                    if block_type == "table":
                        table_html = block.get("html", "") or ""
                        blocks.append(ParsedBlock(
                            block_id=block_id,
                            page=page_num,
                            block_type="table",
                            content=text[:3000],
                            table_html=table_html,
                            confidence=0.9,
                            parser="mineru",
                        ))
                        total_tables += 1
                    elif block_type == "image":
                        blocks.append(ParsedBlock(
                            block_id=block_id,
                            page=page_num,
                            block_type="figure_caption",
                            content=block.get("caption", "") or "",
                            confidence=0.85,
                            parser="mineru",
                        ))
                        figures.append(ParsedFigure(
                            figure_id=block_id,
                            page=page_num,
                            image_path=block.get("image_path", ""),
                            caption=block.get("caption", "") or "",
                            parser="mineru",
                        ))
                    else:
                        if self._is_heading(text):
                            current_section = self._normalize_section(text)
                        blocks.append(ParsedBlock(
                            block_id=block_id,
                            page=page_num,
                            block_type="heading" if self._is_heading(text) else "paragraph",
                            content=text,
                            confidence=0.95,
                            parser="mineru",
                        ))
                        sections.setdefault(current_section, "")
                        sections[current_section] += text + "\n"

            with open(pdf_path, "rb") as f:
                import hashlib
                pdf_hash = hashlib.sha256(f.read()).hexdigest()[:16]

            return ParsedDocument(
                pdf_path=pdf_path,
                pdf_hash=pdf_hash,
                parser_used="mineru",
                total_pages=len(result.get("pages", [])),
                total_blocks=len(blocks),
                total_tables=total_tables,
                total_figures=len(figures),
                blocks=blocks,
                figures=figures,
                sections=sections,
                metadata={"parser": "mineru"},
                latency_ms=int((time.time() - start) * 1000),
            )

        except ImportError:
            logger.warning("[Parser] MinerU 未安装，回退到 PyMuPDF")
            fallback = PyMuPDFParser()
            doc = fallback.parse(pdf_path)
            doc.fallback_chain = ["mineru_missing", "pymupdf"]
            return doc
        except Exception as e:
            logger.error(f"[Parser] MinerU 解析失败: {e}，回退到 PyMuPDF")
            fallback = PyMuPDFParser()
            doc = fallback.parse(pdf_path)
            doc.fallback_chain = ["mineru_error", "pymupdf"]
            doc.metadata["mineru_error"] = str(e)
            return doc

    def _is_heading(self, text: str) -> bool:
        if not text:
            return False
        import re
        text = text.strip()
        if re.match(r"^\d+\.?\s+[A-Z]", text) and len(text) < 80:
            return True
        if re.match(r"^(Introduction|Materials|Methods|Results|Discussion|Conclusion|Synthesis|Characterization|Kinetics|Activity)", text, re.I):
            return True
        return False

    def _normalize_section(self, text: str) -> str:
        text = text.strip().lower()
        if any(k in text for k in ["introduction", "abstract"]):
            return "abstract"
        if any(k in text for k in ["synthes", "preparat", "method"]):
            return "synthesis"
        if any(k in text for k in ["character", "tem", "sem"]):
            return "characterization"
        if any(k in text for k in ["kinetic", "michaelis", "km", "vmax"]):
            return "kinetics"
        if any(k in text for k in ["assay", "activity", "peroxidase"]):
            return "assay"
        return "other"


# ─── 解析器路由工厂 ───────────────────────────────────────────

def create_parser(
    preferred: Literal["pymupdf", "docling", "mineru"] = "auto",
    enable_fallback: bool = True,
) -> BaseParser:
    """
    创建解析器实例

    参数：
        preferred: 指定解析器（"auto" = 自动选择）
        enable_fallback: 是否启用自动 fallback

    路由策略：
        auto → 优先 docling（如果可用），否则 pymupdf，mineru 作为 fallback
        pymupdf → 纯 pymupdf，最快
        docling → docling 为主，pymupdf fallback
        mineru → mineru 为主，pymupdf fallback
    """
    if preferred == "pymupdf":
        return PyMuPDFParser()

    if preferred == "docling":
        docling_parser = DoclingParser()
        if docling_parser.can_parse(""):
            return docling_parser
        logger.warning("[Parser] Docling 不可用，回退到 PyMuPDF")
        return PyMuPDFParser()

    if preferred == "mineru":
        mineru_parser = MinerUParser()
        if mineru_parser.can_parse(""):
            return mineru_parser
        logger.warning("[Parser] MinerU 不可用，回退到 PyMuPDF")
        return PyMuPDFParser()

    # auto 模式
    # 优先 Docling，其次 PyMuPDF
    docling_parser = DoclingParser()
    if docling_parser.can_parse(""):
        logger.info("[Parser] 自动选择 Docling 作为主解析器")
        return docling_parser

    logger.info("[Parser] 自动选择 PyMuPDF 作为主解析器")
    return PyMuPDFParser()


def parse_pdf(
    pdf_path: str,
    preferred: Literal["pymupdf", "docling", "mineru"] = "auto",
    enable_fallback: bool = True,
) -> ParsedDocument:
    """
    统一解析入口

    用法：
        doc = parse_pdf("/path/to/paper.pdf")
        for block in doc.blocks:
            print(block.content[:100], block.block_type)
    """
    parser = create_parser(preferred=preferred)
    return parser.parse(pdf_path)
