"""
文档预处理智能体 (Ingestion Agent)
职责: 接收PDF文献，清洗分页，识别文档结构（摘要/引言/实验/结果/结论）
提取所有图表并保存为图片文件
"""
import os
import json
import base64
from pathlib import Path
from typing import Optional
import fitz  # PyMuPDF
from crewai import Agent, Task, Crew
from crewai.tools import BaseTool
from pydantic import Field
from loguru import logger

from src.config.settings import settings
from src.models.data_models import PaperExtraction, AgentStatus
from src.utils.llm_factory import create_extraction_llm
from src.utils.logger import Timer


# ─── 工具定义 ──────────────────────────────────────────────────

class PDFExtractTool(BaseTool):
    """从PDF提取结构化文本和图像"""
    name: str = "pdf_extract"
    description: str = (
        "从PDF文件中提取文本内容，识别文档各节结构（摘要、引言、方法、结果、结论），"
        "并提取所有图表保存为图片文件。"
        "输入: PDF文件路径。输出: JSON格式的结构化文档内容。"
    )

    def _run(self, pdf_path: str) -> str:
        try:
            pdf_path = Path(pdf_path)
            if not pdf_path.exists():
                return json.dumps({"error": f"PDF not found: {pdf_path}"})

            doc = fitz.open(str(pdf_path))
            paper_id = pdf_path.stem

            # 输出目录
            img_dir = Path(settings.data_dir) / "processed" / paper_id / "figures"
            img_dir.mkdir(parents=True, exist_ok=True)

            full_text = ""
            sections = {
                "abstract": "",
                "introduction": "",
                "methods": "",
                "results": "",
                "discussion": "",
                "conclusion": "",
                "references": "",
                "other": ""
            }

            current_section = "other"
            section_keywords = {
                "abstract": ["abstract"],
                "introduction": ["introduction", "background"],
                "methods": ["method", "experimental", "materials and method", "synthesis"],
                "results": ["result", "finding"],
                "discussion": ["discussion"],
                "conclusion": ["conclusion", "summary"],
                "references": ["reference", "bibliography"],
            }

            figures_extracted = []

            for page_num, page in enumerate(doc):
                # 提取文本
                text = page.get_text("text")
                full_text += text + "\n"

                # 检测节标题
                for line in text.split("\n"):
                    line_lower = line.strip().lower()
                    for section, keywords in section_keywords.items():
                        if any(line_lower.startswith(kw) for kw in keywords) and len(line_lower) < 60:
                            current_section = section
                            break

                sections[current_section] += text + "\n"

                # 提取图像
                images = page.get_images(full=True)
                for img_idx, img_ref in enumerate(images):
                    xref = img_ref[0]
                    try:
                        base_image = doc.extract_image(xref)
                        img_bytes = base_image["image"]
                        img_ext = base_image["ext"]
                        img_filename = f"page{page_num+1}_fig{img_idx+1}.{img_ext}"
                        img_path = img_dir / img_filename
                        with open(img_path, "wb") as f:
                            f.write(img_bytes)
                        figures_extracted.append({
                            "path": str(img_path),
                            "page": page_num + 1,
                            "index": img_idx + 1,
                            "figure_id": f"page{page_num+1}_fig{img_idx+1}"
                        })
                    except Exception as e:
                        logger.warning(f"Failed to extract image {xref}: {e}")

            # 提取基本元数据（尝试从第一页文本）
            metadata = doc.metadata
            result = {
                "paper_id": paper_id,
                "title": metadata.get("title", ""),
                "author": metadata.get("author", ""),
                "total_pages": len(doc),
                "sections": {k: v[:3000] for k, v in sections.items()},  # 截断避免token超限
                "full_text_preview": full_text[:2000],
                "figures_extracted": figures_extracted,
                "figures_dir": str(img_dir),
                "status": "success"
            }
            doc.close()
            return json.dumps(result, ensure_ascii=False, indent=2)

        except Exception as e:
            logger.error(f"PDF extraction failed: {e}")
            return json.dumps({"error": str(e), "status": "failed"})


class MetadataExtractTool(BaseTool):
    """使用LLM从文本中提取文献元数据"""
    name: str = "metadata_extract"
    description: str = (
        "使用LLM从文献文本中提取标题、作者、期刊、年份、DOI等元数据。"
        "输入: 文献首页文本内容。输出: JSON格式元数据。"
    )

    def _run(self, text_content: str) -> str:
        from openai import OpenAI
        try:
            client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url
            )
            prompt = f"""从以下科学文献文本中提取元数据，以JSON格式返回：
{{
  "title": "文章标题",
  "authors": ["作者1", "作者2"],
  "year": 年份数字,
  "journal": "期刊名称",
  "doi": "DOI编号或null",
  "pmid": "PubMed ID或null",
  "abstract": "摘要文本（前500字符）"
}}

文献文本：
{text_content[:3000]}

只返回JSON，不要其他内容。"""

            resp = client.chat.completions.create(
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                response_format={"type": "json_object"}
            )
            return resp.choices[0].message.content
        except Exception as e:
            return json.dumps({"error": str(e)})


# ─── Agent 定义 ─────────────────────────────────────────────────

def create_ingestion_agent() -> Agent:
    return Agent(
        role="文档预处理专家",
        goal=(
            "精确解析科学文献PDF，提取完整文本内容，"
            "识别文档各节结构（摘要、方法、结果等），"
            "提取所有图表并保存，为后续智能体准备高质量数据。"
        ),
        backstory=(
            "你是一位专业的科学文献处理专家，擅长解析复杂的学术PDF文件。"
            "你熟悉纳米材料领域的论文结构，能够准确识别各章节内容，"
            "并高效提取文中所有图表。你的工作是整个提取流水线的基础。"
        ),
        tools=[PDFExtractTool(), MetadataExtractTool()],
        llm=create_extraction_llm(),
        verbose=True,
        max_iter=5,
    )


def create_ingestion_task(agent: Agent, pdf_path: str) -> Task:
    return Task(
        description=f"""
处理以下PDF文献文件：{pdf_path}

步骤：
1. 使用 pdf_extract 工具提取PDF中的文本和图像
2. 分析提取结果，识别文档各节结构
3. 使用 metadata_extract 工具从文本中提取文献元数据
4. 整理图表列表，记录每张图的路径和位置

输出格式（JSON）：
{{
  "paper_id": "...",
  "title": "...",
  "authors": [...],
  "year": ...,
  "journal": "...",
  "doi": "...",
  "abstract": "...",
  "sections_summary": {{
    "abstract": "前200字...",
    "methods": "前200字...",
    "results": "前200字..."
  }},
  "figures": [
    {{"figure_id": "page1_fig1", "path": "...", "page": 1}}
  ],
  "total_figures": ...,
  "ingestion_notes": "处理备注"
}}
""",
        expected_output="包含文献元数据、各节文本摘要和图表列表的JSON字符串",
        agent=agent,
    )


# ─── 主入口函数 ──────────────────────────────────────────────────

def run_ingestion(pdf_path: str, paper: Optional[PaperExtraction] = None) -> dict:
    """
    运行文档预处理流程
    """
    log = logger.bind(trace_id=Path(pdf_path).stem[:12], category="agent")
    log.info("[IngestionAgent] ▶ 开始文档预处理")
    log.info(f"  PDF路径: {pdf_path}")

    agent = create_ingestion_agent()
    task = create_ingestion_task(agent, pdf_path)

    crew = Crew(agents=[agent], tasks=[task], verbose=True)

    with Timer("IngestionAgent.crew_kickoff", trace_id=Path(pdf_path).stem[:12], category="agent"):
        result = crew.kickoff()

    log.info("[IngestionAgent] ✓ 文档预处理完成")

    try:
        raw = result.raw if hasattr(result, "raw") else str(result)
        if raw.strip().startswith("```"):
            raw = raw.strip().split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        log.info(f"  标题: {parsed.get('title', 'N/A')}")
        log.info(f"  总页数: {parsed.get('total_pages', 'N/A')}")
        log.info(f"  图表数: {len(parsed.get('figures_extracted', []))}")
        return parsed
    except Exception as e:
        log.error(f"[IngestionAgent] ✗ 结果解析失败: {e}")
        return {"error": str(e), "raw": str(result)}
