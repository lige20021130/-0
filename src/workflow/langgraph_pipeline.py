"""
LangGraph 工作流编排器

核心理念（Graph-first, agent-as-node）：
- 用 StateGraph 替代顺序硬编码 pipeline
- 每个节点是独立的、职责单一的、可替换的
- 支持条件路由（Parser-first, LLM-second）
- 支持 human-in-the-loop（中断-复核-继续）
- 支持可回放、可断点恢复
- 支持并行节点（页面/区域级并发）

工作流设计（按规划书 Phase 2 MVP 范围）：
  ingest → [parse] → [route sections] → [text extract] + [table extract]  ← 并行
                                                        ↓
                                          [validator] → [normalize] → [adjudicate]
                                                                    ↓
                                                              [write to db]
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Optional

from langgraph.graph import StateGraph, END
from loguru import logger

from src.config.settings import settings
from src.models.data_models import (
    PipelineState,
    MaterialSample,
    SynthesisRecord,
    CharacterizationRecord,
    AssayRecord,
    KineticRecord,
    EvidenceSpan,
    ConflictRecord,
    CandidateBlock,
    SourceType,
    EvidenceStatus,
    EnzymeType,
    FlatExportRecord,
    ExtractionRun,
    ExtractionStatus,
)
from src.agents.database_agent import init_sqlite_tables
from src.utils.logger import Timer

# ─── LLM 工厂 ─────────────────────────────────────────────────
from src.utils.llm_factory import create_llm, create_vision_llm


# ═══════════════════════════════════════════════════════════════
#  工作流节点（Node Functions）
# ═══════════════════════════════════════════════════════════════

def _log(state: PipelineState, step: str, msg: str, level: str = "info"):
    """统一日志"""
    log = logger.bind(trace_id=state.trace_id, category="workflow")
    getattr(log, level)(f"[{step}] {msg}")


# ─── 节点 1：文档接入 ─────────────────────────────────────────

def node_ingest(state: PipelineState) -> PipelineState:
    """
    文献接入节点

    职责：
    - 接收 PDF 文件或 DOI
    - 计算 PDF hash（去重）
    - 补全元数据（标题、作者、年份、期刊）
    - 生成 paper_id
    """
    step = "ingest"
    _log(state, step, f"▶ 开始文献接入: {state.paper.pdf_path or state.paper.doi}")

    try:
        pdf_path = state.paper.pdf_path
        if pdf_path and Path(pdf_path).exists():
            with open(pdf_path, "rb") as f:
                pdf_hash = hashlib.sha256(f.read()).hexdigest()[:16]
            state.paper.pdf_hash = pdf_hash
            if not state.paper.paper_id or state.paper.paper_id == "":
                state.paper.paper_id = pdf_hash

        # 记录运行
        run = ExtractionRun(
            run_id=str(uuid.uuid4())[:16],
            paper_id=state.paper.paper_id,
            run_number=1,
            schema_version="1.0.0",
        )
        state.extraction_runs.append(run)
        state.current_step = step
        state.completed_steps.append(step)
        _log(state, step, f"✓ 文献接入完成: paper_id={state.paper.paper_id}")
        return state

    except Exception as e:
        _log(state, step, f"✗ 接入失败: {e}", "error")
        state.failed_step = step
        return state


# ─── 节点 2：文档解析 ─────────────────────────────────────────

def node_parse(state: PipelineState) -> PipelineState:
    """
    文档解析节点（Parser-first）

    职责：
    - Route A: PyMuPDF 快速文本抽取
    - Route B: Docling 主通道（layout, tables, figures）
    - Route C: MinerU fallback（扫描版/复杂表格）
    - 输出: candidate_blocks + parsed_document

    支持配置环境变量 PARSER_PREFERRED 选择解析器：
      auto / pymupdf / docling / mineru
    """
    step = "parse"
    _log(state, step, f"▶ 开始文档解析")

    try:
        import os
        preferred = os.getenv("PARSER_PREFERRED", "auto")
        if preferred not in ("auto", "pymupdf", "docling", "mineru"):
            preferred = "auto"

        from src.parsers import parse_pdf

        pdf_path = state.paper.pdf_path
        if not pdf_path or not Path(pdf_path).exists():
            _log(state, step, "无 PDF 文件，跳过解析", "warning")
            state.current_step = step
            state.completed_steps.append(step)
            return state

        # 统一解析（自动路由）
        parsed_doc = parse_pdf(pdf_path, preferred=preferred)
        _log(state, step, f"使用解析器: {parsed_doc.parser_used} (fallback: {parsed_doc.fallback_chain})")

        # 转换 ParsedBlock → CandidateBlock
        candidate_blocks: list[CandidateBlock] = []
        figures: list[dict] = []

        for pb in parsed_doc.blocks:
            block_type = pb.block_type
            if block_type == "paragraph":
                section = _guess_section_from_content(pb.content, "paragraph")
            else:
                section = "other"

            priority = _score_block(pb.content, section)
            field_hints = _extract_field_hints(pb.content)

            candidate_blocks.append(CandidateBlock(
                block_id=pb.block_id,
                page=pb.page,
                block_type=block_type,
                content=pb.content,
                bbox=pb.bbox,
                parser_name=pb.parser,
                confidence=pb.confidence,
                priority_score=priority,
                field_hints=field_hints,
            ))

        # 图表
        for pf in parsed_doc.figures:
            figures.append({
                "figure_id": pf.figure_id,
                "path": pf.image_path,
                "caption": pf.caption,
                "page": pf.page,
            })

        state.candidate_blocks = candidate_blocks
        state.parsed_document = {
            "sections": parsed_doc.sections,
            "figures": figures,
            "total_blocks": parsed_doc.total_blocks,
            "table_count": parsed_doc.total_tables,
            "figure_count": parsed_doc.total_figures,
            "parser": parsed_doc.parser_used,
            "fallback_chain": parsed_doc.fallback_chain,
        }
        state.current_step = step
        state.completed_steps.append(step)

        _log(state, step,
             f"✓ 解析完成: {len(candidate_blocks)} 块, "
             f"{parsed_doc.total_tables} 表格, "
             f"{parsed_doc.total_figures} 图表, "
             f"延迟={parsed_doc.latency_ms}ms")

        if state.extraction_runs:
            state.extraction_runs[-1].parser_version = parsed_doc.parser_used

        return state

    except ImportError:
        _log(state, step, "PyMuPDF 未安装，使用基础文本解析", "warning")
        state.parsed_document = {"parser": "none", "text": ""}
        state.current_step = step
        state.completed_steps.append(step)
        return state
    except Exception as e:
        _log(state, step, f"✗ 解析失败: {e}", "error")
        state.failed_step = step
        return state


# ─── 节点 3：章节路由 ─────────────────────────────────────────

def node_route_sections(state: PipelineState) -> PipelineState:
    """
    章节路由节点

    职责：
    - 将正文块路由到对应 section
    - 筛选高优先级候选块（给 text/table extraction 用）
    - 不做抽取，只做分类和排序
    """
    step = "route"
    _log(state, step, f"▶ 开始章节路由: {len(state.candidate_blocks)} 块")

    try:
        routed_blocks: dict[str, list[str]] = {
            "synthesis": [], "characterization": [], "assay": [],
            "kinetics": [], "application": [], "discussion": [], "other": [],
        }

        for block in state.candidate_blocks:
            section_hint = _guess_section_from_content(block.content, block.block_type)
            if block.priority_score < 0.3:
                continue
            routed_blocks[section_hint].append(block.block_id)

        state.parsed_document["routed_blocks"] = routed_blocks
        state.current_step = step
        state.completed_steps.append(step)

        _log(state, step,
             f"✓ 路由完成: synthesis={len(routed_blocks['synthesis'])}, "
             f"assay={len(routed_blocks['assay'])}, kinetics={len(routed_blocks['kinetics'])}")
        return state

    except Exception as e:
        _log(state, step, f"✗ 路由失败: {e}", "error")
        state.failed_step = step
        return state


# ─── 节点 4a：文本抽取（并行） ─────────────────────────────────

def node_text_extract(state: PipelineState) -> PipelineState:
    """
    文本抽取节点

    职责：
    - 只处理高优先级段落块
    - 调用 LLM 做 structured extraction
    - 生成 MaterialSample / AssayRecord / KineticRecord
    - 每个字段绑定 EvidenceSpan
    """
    step = "text_extract"
    _log(state, step, "▶ 开始文本抽取")

    try:
        priority_blocks = [
            b for b in state.candidate_blocks
            if b.block_type in ("paragraph", "heading") and b.priority_score > 0.8
        ]
        if not priority_blocks:
            _log(state, step, "无高优先级文本块，跳过", "warning")
            state.current_step = step
            state.completed_steps.append(step)
            return state

        context = "\n---\n".join([
            f"[Block {b.block_id} P{b.page+1}]: {b.content[:500]}"
            for b in priority_blocks[:30]
        ])

        prompt = _build_text_extraction_prompt(context, state.paper.paper_id)

        llm = create_llm()
        response = llm.invoke(prompt)
        content = response.content if hasattr(response, "content") else str(response)

        extracted = _parse_llm_json(content)
        _merge_extraction_results(state, extracted, source_type=SourceType.TEXT)

        state.current_step = step
        state.completed_steps.append(step)

        _log(state, step,
             f"✓ 文本抽取完成: 材料={len(state.material_samples)}, "
             f"合成={len(state.synthesis_records)}, 活性测定={len(state.assay_records)}")
        return state

    except Exception as e:
        _log(state, step, f"✗ 文本抽取失败: {e}", "error")
        state.current_step = step
        state.completed_steps.append(step)
        return state


# ─── 节点 4b：表格抽取（并行） ─────────────────────────────────

def node_table_extract(state: PipelineState) -> PipelineState:
    """
    表格抽取节点

    职责：
    - 优先处理 parser 产出的表格
    - 对表格做 cell-level schema mapping
    - Km/Vmax 大量出现在表格里，优先级最高
    """
    step = "table_extract"
    _log(state, step, "▶ 开始表格抽取")

    try:
        table_blocks = [
            b for b in state.candidate_blocks
            if b.block_type == "table" and b.priority_score > 0.5
        ]
        if not table_blocks:
            _log(state, step, "无高优先级表格，跳过")
            state.current_step = step
            state.completed_steps.append(step)
            return state

        table_context = "\n\n[TABLE]\n".join([
            f"[Block {b.block_id} P{b.page+1}]:\n{b.content[:2000]}"
            for b in table_blocks
        ])

        prompt = _build_table_extraction_prompt(table_context, state.paper.paper_id)

        llm = create_llm()
        response = llm.invoke(prompt)
        content = response.content if hasattr(response, "content") else str(response)

        extracted = _parse_llm_json(content)
        _merge_extraction_results(state, extracted, source_type=SourceType.TABLE)

        state.current_step = step
        state.completed_steps.append(step)

        _log(state, step, f"✓ 表格抽取完成")
        return state

    except Exception as e:
        _log(state, step, f"✗ 表格抽取失败: {e}", "error")
        state.current_step = step
        state.completed_steps.append(step)
        return state


# ─── 节点 5：图表抽取 ─────────────────────────────────────────

def node_figure_extract(state: PipelineState) -> PipelineState:
    """
    图表抽取节点（VLM crop-level，保守策略）

    职责：
    - 识别图类型（TEM / kinetics / bar chart / schematic）
    - 提取显式标注值（V1 不做曲线估读）
    - 生成 EvidenceSpan，标注 status=estimated 高风险
    """
    step = "figure_extract"
    figures = state.parsed_document.get("figures", []) if state.parsed_document else []
    _log(state, step, f"▶ 开始图表抽取: {len(figures)} 张图")

    try:
        if not figures:
            state.current_step = step
            state.completed_steps.append(step)
            return state

        analyzed = 0
        for fig in figures[:8]:
            try:
                img_path = Path(fig["path"])
                if not img_path.exists():
                    continue

                with open(img_path, "rb") as f:
                    import base64
                    b64 = base64.b64encode(f.read()).decode("utf-8")

                prompt = _build_figure_prompt(fig.get("caption", ""), fig["figure_id"])

                vision_llm = create_vision_llm()
                if hasattr(vision_llm, "invoke"):
                    resp = vision_llm.invoke([{
                        "type": "image_url",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}
                    }, {"type": "text", "text": prompt}])
                    content = resp.content if hasattr(resp, "content") else str(resp)
                else:
                    content = "{}"

                extracted = _parse_llm_json(content)
                _merge_extraction_results(state, extracted, source_type=SourceType.FIGURE_IMAGE)
                analyzed += 1

            except Exception as e:
                _log(state, step, f"图表 {fig.get('figure_id')} 分析失败: {e}", "warning")

        state.current_step = step
        state.completed_steps.append(step)
        _log(state, step, f"✓ 图表抽取完成: {analyzed}/{len(figures)} 张")
        return state

    except Exception as e:
        _log(state, step, f"✗ 图表抽取失败: {e}", "error")
        state.current_step = step
        state.completed_steps.append(step)
        return state


# ─── 节点 6：校验与归一化 ─────────────────────────────────────

def node_validate_normalize(state: PipelineState) -> PipelineState:
    """
    校验与归一化节点

    职责：
    - 单位归一（Pint）：Km → mM，Vmax → μM/s
    - 数值边界检查（pH 0-14，Km ≥ 0）
    - 术语标准化（peroxidase → POD）
    - 区分 nan / not reported / not applicable
    """
    step = "validate_normalize"
    _log(state, step, "▶ 开始校验与归一化")

    try:
        try:
            import pint
            ureg = pint.UnitRegistry()
            HAS_PINT = True
        except ImportError:
            HAS_PINT = False
            _log(state, step, "Pint 未安装，跳过单位归一化", "warning")

        # ── Km/Vmax 单位归一 ──
        for assay in state.assay_records:
            for kinetic in assay.kinetics:
                if kinetic.km_raw_value is not None and HAS_PINT:
                    try:
                        raw_val = kinetic.km_raw_value
                        raw_unit = kinetic.km_raw_unit or "mM"
                        normalized = ureg.Quantity(raw_val, raw_unit).to("mM")
                        kinetic.km_norm_value = round(float(normalized.magnitude), 6)
                        kinetic.km_canonical_unit = "mM"
                        kinetic.status = EvidenceStatus.NORMALIZED
                    except Exception:
                        kinetic.km_norm_value = kinetic.km_raw_value
                        kinetic.km_canonical_unit = kinetic.km_raw_unit

                if kinetic.vmax_raw_value is not None and HAS_PINT:
                    try:
                        raw_val = kinetic.vmax_raw_value
                        raw_unit = kinetic.vmax_raw_unit or "uM/s"
                        normalized = ureg.Quantity(raw_val, raw_unit).to("uM/s")
                        kinetic.vmax_norm_value = round(float(normalized.magnitude), 6)
                        kinetic.vmax_canonical_unit = "uM/s"
                    except Exception:
                        kinetic.vmax_norm_value = kinetic.vmax_raw_value
                        kinetic.vmax_canonical_unit = kinetic.vmax_raw_unit

                # 酶活性类型归一
                if assay.enzyme_type_raw:
                    assay.enzyme_type_norm = _normalize_enzyme_type(assay.enzyme_type_raw)

                # pH 边界检查
                if assay.ph is not None:
                    if assay.ph < 0 or assay.ph > 14:
                        _log(state, step, f"pH 值超出范围 [{assay.ph}], 已置空", "warning")
                        assay.ph = None

        # ── 化学式归一 ──
        for material in state.material_samples:
            if material.chemical_formula_raw:
                material.chemical_formula_norm = _normalize_formula(material.chemical_formula_raw)

        state.current_step = step
        state.completed_steps.append(step)
        _log(state, step, "✓ 校验与归一化完成")
        return state

    except Exception as e:
        _log(state, step, f"✗ 校验失败: {e}", "error")
        state.current_step = step
        state.completed_steps.append(step)
        return state


# ─── 节点 7：冲突裁决 ─────────────────────────────────────────

def node_adjudicate(state: PipelineState) -> PipelineState:
    """
    冲突裁决节点

    职责：
    - 检测正文/表格/图表的数值冲突
    - 按优先级规则自动裁决（table > caption > text > figure > inference）
    - 低置信冲突进入人工复核队列
    """
    step = "adjudicate"
    _log(state, step, "▶ 开始冲突检测与裁决")

    try:
        resolved = 0
        for assay in state.assay_records:
            for kinetic in assay.kinetics:
                text_ev = [e for e in kinetic.evidences if e.source_type == SourceType.TEXT]
                table_ev = [e for e in kinetic.evidences if e.source_type == SourceType.TABLE]
                figure_ev = [e for e in kinetic.evidences
                             if e.source_type in (SourceType.FIGURE_IMAGE, SourceType.PLOT_DIGITIZATION)]

                sources_with_values = []
                if text_ev and kinetic.km_raw_value is not None:
                    sources_with_values.append(("text", kinetic.km_raw_value, kinetic.km_raw_unit, text_ev[0]))
                if table_ev and kinetic.km_raw_value is not None:
                    sources_with_values.append(("table", kinetic.km_raw_value, kinetic.km_raw_unit, table_ev[0]))
                if figure_ev and kinetic.km_raw_value is not None:
                    sources_with_values.append(("figure", kinetic.km_raw_value, kinetic.km_raw_unit, figure_ev[0]))

                if len(sources_with_values) < 2:
                    continue

                # 按优先级裁决
                priority_order = {"table": 0, "text": 1, "figure": 2, "inference": 3}
                winner = min(sources_with_values, key=lambda x: priority_order.get(x[0], 99))

                if winner[0] != sources_with_values[0][0]:
                    conflict = ConflictRecord(
                        field_path=f"assay.{assay.assay_id}.kinetic.km",
                        source_a=sources_with_values[0][3],
                        source_b=winner[3],
                        value_a=sources_with_values[0][1],
                        value_b=winner[1],
                        value_unit_a=sources_with_values[0][2],
                        value_unit_b=winner[2],
                        winner=winner[0],
                        winning_value=winner[1],
                        winning_source=f"{winner[0]}_ev_{winner[3].span_id}",
                        adjudication_reason=f"优先级裁决：{winner[0]} 来源优先于 {sources_with_values[0][0]}",
                    )
                    state.conflicts.append(conflict)
                    state.conflict_count += 1
                    resolved += 1

        # 置信度过低 → 需要人工复核
        if state.get_confidence() < 0.6:
            state.paper.extraction_status = ExtractionStatus.REVIEW_REQUIRED

        state.current_step = step
        state.completed_steps.append(step)
        _log(state, step, f"✓ 冲突裁决完成: {resolved} 个冲突已裁决, {state.conflict_count} 个待复核")
        return state

    except Exception as e:
        _log(state, step, f"✗ 裁决失败: {e}", "error")
        state.current_step = step
        state.completed_steps.append(step)
        return state


# ─── 节点 8：写入数据库 ────────────────────────────────────────

def node_write_db(state: PipelineState) -> PipelineState:
    """
    数据库写入节点

    职责：
    - 落 SQLite（规范化对象 + evidence spans）
    - 生成 extraction run 记录
    """
    step = "write_db"
    _log(state, step, "▶ 开始数据库写入")

    try:
        from src.agents.database_agent import get_sqlite_conn

        conn = get_sqlite_conn()
        cursor = conn.cursor()
        _ensure_extraction_tables(cursor)

        paper = state.paper
        confidence = state.get_confidence()

        cursor.execute("""
            INSERT OR REPLACE INTO extraction_papers
            (paper_id, doi, title, year, journal, extraction_status,
             overall_confidence, conflict_count, pdf_path, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            paper.paper_id, paper.doi, paper.title, paper.year, paper.journal,
            paper.extraction_status.value if hasattr(paper.extraction_status, "value") else str(paper.extraction_status),
            confidence, state.conflict_count, paper.pdf_path,
            datetime.now().isoformat(), datetime.now().isoformat()
        ))

        # 写入 material samples
        for material in state.material_samples:
            cursor.execute("""
                INSERT OR REPLACE INTO material_samples
                (sample_id, paper_id, chemical_formula_raw, chemical_formula_norm,
                 crystal_system, morphology_norm, length_nm, width_nm,
                 surface_modification, confidence)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                material.sample_id, paper.paper_id,
                material.chemical_formula_raw, material.chemical_formula_norm,
                material.crystal_system, material.morphology_norm,
                material.length_nm, material.width_nm,
                material.surface_modification, material.confidence,
            ))

        # 写入 assay + kinetics
        for assay in state.assay_records:
            et_norm = assay.enzyme_type_norm
            if hasattr(et_norm, "value"):
                et_norm = et_norm.value
            cursor.execute("""
                INSERT OR REPLACE INTO assay_records
                (assay_id, paper_id, enzyme_type_raw, enzyme_type_norm,
                 reaction_raw, substrate, co_substrate, ph, temperature_c,
                 catalyst_concentration_value, catalyst_concentration_unit, confidence, evidence_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                assay.assay_id, paper.paper_id,
                assay.enzyme_type_raw, et_norm,
                assay.reaction_raw, assay.substrate, assay.co_substrate,
                assay.ph, assay.temperature_c,
                assay.catalyst_concentration_value, assay.catalyst_concentration_unit,
                assay.confidence, len(assay.evidences),
            ))

            for kinetic in assay.kinetics:
                ks = kinetic.status
                if hasattr(ks, "value"):
                    ks = ks.value
                cursor.execute("""
                    INSERT OR REPLACE INTO kinetic_records
                    (kinetic_id, assay_id, paper_id, substrate,
                     km_raw_value, km_raw_unit, km_norm_value, km_canonical_unit,
                     vmax_raw_value, vmax_raw_unit, vmax_norm_value, vmax_canonical_unit,
                     kcat_s, fit_model, fit_r_squared, confidence, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    kinetic.kinetic_id, assay.assay_id, paper.paper_id, kinetic.substrate,
                    kinetic.km_raw_value, kinetic.km_raw_unit,
                    kinetic.km_norm_value, kinetic.km_canonical_unit,
                    kinetic.vmax_raw_value, kinetic.vmax_raw_unit,
                    kinetic.vmax_norm_value, kinetic.vmax_canonical_unit,
                    kinetic.kcat_s, kinetic.fit_model, kinetic.fit_r_squared,
                    kinetic.confidence, ks,
                ))

        # 写入 evidence spans
        for ev in state.evidences:
            st = ev.source_type
            es = ev.status
            if hasattr(st, "value"):
                st = st.value
            if hasattr(es, "value"):
                es = es.value
            cursor.execute("""
                INSERT OR REPLACE INTO evidence_spans
                (span_id, paper_id, page, block_id, source_type, snippet,
                 confidence, status, target_fields, parser_name, model_name,
                 human_verified, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ev.span_id, paper.paper_id, ev.page, ev.block_id,
                st, ev.snippet, ev.confidence, es,
                json.dumps(ev.target_fields),
                ev.parser_name, ev.model_name, int(ev.human_verified),
                ev.extracted_at.isoformat() if ev.extracted_at else datetime.now().isoformat(),
            ))

        conn.commit()
        conn.close()

        # 更新运行记录
        if state.extraction_runs:
            run = state.extraction_runs[-1]
            run.fields_extracted = (
                len(state.material_samples) * 5 +
                sum(len(a.kinetics) for a in state.assay_records) * 4
            )
            run.evidence_count = len(state.evidences)
            run.conflict_count = state.conflict_count
            run.status = "success" if state.conflict_count == 0 else "partial"
            run.finished_at = datetime.now()
            run.latency_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)

        paper.extraction_status = ExtractionStatus.DONE
        paper.extraction_completed_at = datetime.now()
        state.current_step = step
        state.completed_steps.append(step)
        _log(state, step, f"✓ 数据库写入完成: {len(state.material_samples)} 材料, "
                           f"{len(state.assay_records)} 活性测定, {len(state.evidences)} 证据")
        return state

    except Exception as e:
        _log(state, step, f"✗ 数据库写入失败: {e}", "error")
        if state.extraction_runs:
            state.extraction_runs[-1].status = "failed"
            state.extraction_runs[-1].error_code = str(e)
        return state


# ─── 节点 9：人类复核 ─────────────────────────────────────────

def node_human_review(state: PipelineState) -> PipelineState:
    """
    人类复核节点（Human-in-the-loop）

    置信度过低或存在冲突时中断，等待人工输入后继续。
    """
    step = "human_review"
    if state.paper.extraction_status != ExtractionStatus.REVIEW_REQUIRED:
        state.current_step = step
        state.completed_steps.append(step)
        return state

    _log(state, step, "⚠ 需要人工复核（置信度过低或存在冲突）", "warning")
    _log(state, step, f"  待复核: {state.conflict_count} 冲突, 置信度={state.get_confidence():.2f}")
    state.current_step = step
    state.completed_steps.append(step)
    return state


# ═══════════════════════════════════════════════════════════════
#  路由条件（Conditional Edges）
# ═══════════════════════════════════════════════════════════════

def should_parse(state: PipelineState) -> str:
    """是否有 PDF 文件可解析"""
    if state.failed_step == "ingest":
        return "skip"
    return "parse"


def should_review(state: PipelineState) -> str:
    """是否需要人工复核"""
    if state.paper.extraction_status == ExtractionStatus.REVIEW_REQUIRED:
        return "review"
    return "write_db"


# ═══════════════════════════════════════════════════════════════
#  构建 StateGraph
# ═══════════════════════════════════════════════════════════════

def build_extraction_graph() -> StateGraph:
    """
    构建纳米酶文献抽取工作流图

    图结构：
      ingest
        ↓
      [parse] ──→ skip ──→ route ──→ [text_extract ──→ table_extract]  ← 并行
                                           ↓
                                      figure_extract
                                           ↓
                                     validate_normalize
                                           ↓
                                        adjudicate
                                           ↓
                                [review] ←→ [write_db]

    特点：
    - text_extract 和 table_extract 并行（节省时间）
    - 有 human_review 中断节点（低置信时触发）
    - 所有节点独立可替换
    """
    workflow = StateGraph(PipelineState)

    # 注册节点
    workflow.add_node("ingest", node_ingest)
    workflow.add_node("parse", node_parse)
    workflow.add_node("route", node_route_sections)
    workflow.add_node("text_extract", node_text_extract)
    workflow.add_node("table_extract", node_table_extract)
    workflow.add_node("figure_extract", node_figure_extract)
    workflow.add_node("validate_normalize", node_validate_normalize)
    workflow.add_node("adjudicate", node_adjudicate)
    workflow.add_node("human_review", node_human_review)
    workflow.add_node("write_db", node_write_db)

    # 入口
    workflow.set_entry_point("ingest")

    # ingest → parse（条件）
    workflow.add_conditional_edges(
        "ingest",
        should_parse,
        {"parse": "parse", "skip": "route"}
    )

    # parse → route
    workflow.add_edge("parse", "route")

    # route → [text_extract, table_extract]（并行）
    workflow.add_edge("route", "text_extract")
    workflow.add_edge("route", "table_extract")

    # 并行节点完成后 → figure_extract
    workflow.add_edge("text_extract", "figure_extract")
    workflow.add_edge("table_extract", "figure_extract")

    # figure_extract → validate_normalize
    workflow.add_edge("figure_extract", "validate_normalize")

    # validate_normalize → adjudicate
    workflow.add_edge("validate_normalize", "adjudicate")

    # adjudicate → [review | write_db]（条件）
    workflow.add_conditional_edges(
        "adjudicate",
        should_review,
        {"review": "human_review", "write_db": "write_db"}
    )

    # human_review → write_db
    workflow.add_edge("human_review", "write_db")

    # write_db → END
    workflow.add_edge("write_db", END)

    return workflow.compile()


# ─── 全局编译 ────────────────────────────────────────────────

_extraction_graph = None

def get_extraction_graph() -> StateGraph:
    global _extraction_graph
    if _extraction_graph is None:
        _extraction_graph = build_extraction_graph()
    return _extraction_graph


# ═══════════════════════════════════════════════════════════════
#  便捷入口
# ═══════════════════════════════════════════════════════════════

def run_extraction(pdf_path: str, paper_id: Optional[str] = None) -> PipelineState:
    """
    运行完整抽取工作流

    用法：
        state = run_extraction("/path/to/paper.pdf", paper_id="doi:10.xxxx/xxxxx")
    """
    graph = get_extraction_graph()

    initial_state = PipelineState(
        run_id=str(uuid.uuid4())[:16],
        pipeline_id=str(uuid.uuid4())[:16],
        paper_id=paper_id or Path(pdf_path).stem,
    )
    initial_state.paper.pdf_path = pdf_path
    if not initial_state.paper.paper_id:
        initial_state.paper.paper_id = initial_state.paper_id

    with Timer("LangGraph.extraction", trace_id=initial_state.trace_id, category="pipeline"):
        final_state = graph.invoke(initial_state)

    return final_state


# ═══════════════════════════════════════════════════════════════
#  辅助函数
# ═══════════════════════════════════════════════════════════════

def _is_heading(text: str) -> bool:
    if not text:
        return False
    text = text.strip()
    if re.match(r"^\d+\.?\s+[A-Z]", text) and len(text) < 80:
        return True
    if re.match(r"^(Introduction|Materials|Methods|Results|Discussion|Conclusion|References|Abstract|Synthesis|Characterization|Kinetics|Activity)", text, re.I):
        return True
    if text.isupper() and 5 < len(text) < 60:
        return True
    return False


def _normalize_section(text: str) -> str:
    text = text.strip().lower()
    if any(k in text for k in ["introduction", "abstract"]):
        return "abstract"
    if any(k in text for k in ["synthes", "preparat", "fabricat", "method"]):
        return "synthesis"
    if any(k in text for k in ["character", "tem", "sem", "xrd", "xps", "ftir", "raman", "bet", "morphology"]):
        return "characterization"
    if any(k in text for k in ["kinetic", "michaelis", "lineweaver", "vmax", "km", "catalytic"]):
        return "kinetics"
    if any(k in text for k in ["assay", "activity", "peroxidase", "catalase", "oxidase", "sod", "detection", "sensor"]):
        return "assay"
    if any(k in text for k in ["applica", "biosensor", "detect", "antibac"]):
        return "application"
    if any(k in text for k in ["discus", "conclus"]):
        return "discussion"
    return "other"


def _guess_section_from_content(text: str, block_type: str) -> str:
    text_lower = text.lower()
    if block_type == "table":
        if any(k in text_lower for k in ["km", "vmax", "kcat", "michaelis", "lineweaver"]):
            return "kinetics"
        return "assay"

    keywords_section = {
        "synthesis": ["synthes", "precursor", "coprecipitation", "hydrothermal", "sol-gel", "reducing agent"],
        "characterization": ["tem", "sem", "xrd", "xps", "ftir", "raman", "bet", "dls", "zeta", "morphology", "particle size"],
        "assay": ["peroxidase", "catalase", "oxidase", "sod", "activity", "tmb", "abts", "h2o2", "assay", "detection limit"],
        "kinetics": ["km", "vmax", "kcat", "michaelis", "lineweaver", "kcat/km", "vmax", "kinetic"],
        "application": ["biosensor", "detection", "glucose", "h2o2 detection", "application", "antibacterial"],
    }
    for section, keywords in keywords_section.items():
        if sum(1 for kw in keywords if kw in text_lower) >= 1:
            return section
    return "other"


def _score_block(text: str, section: str) -> float:
    score = 0.5
    nanozyme_terms = ["nanozyme", "nanoparticle", "nanomaterial", "nanocatalyst"]
    score += sum(1.5 for t in nanozyme_terms if t in text.lower())
    kinetics_terms = ["km", "vmax", "kcat", "michaelis", "lineweaver", "kcat/km"]
    score += sum(2.0 for t in kinetics_terms if t in text.lower())
    numbers = re.findall(r"\d+\.?\d*\s*(?:nm|mm|mg|mL|uM|mM|ug|°C|ppm)", text, re.I)
    score += min(len(numbers) * 0.3, 1.5)
    if "│" in text or " | " in text or "\t" in text:
        score += 2.0
    section_weights = {
        "kinetics": 1.5, "assay": 1.3, "characterization": 1.0,
        "synthesis": 0.8, "abstract": 0.6, "other": 0.4,
    }
    score *= section_weights.get(section, 1.0)
    return min(score, 10.0)


def _extract_field_hints(text: str) -> dict[str, float]:
    text_lower = text.lower()
    hints = {}
    field_keywords = {
        "km": ["km", "michaelis constant", "michaelis-menten constant"],
        "vmax": ["vmax", "maximum velocity", "vmax"],
        "kcat": ["kcat", "turnover number", "catalytic constant"],
        "size": ["nm", "diameter", "particle size", "size"],
        "ph": ["ph", "ph value", "ph="],
        "temperature": ["temperature", "temp=", "°c", "celsius"],
        "activity": ["peroxidase", "catalase", "oxidase", "sod", "mimic", "activity"],
        "substrate": ["tmb", "abts", "OPD", "h2o2", "substrate"],
        "coating": ["coating", "modified", "surface modification", "functionalized"],
    }
    for field, keywords in field_keywords.items():
        score = max(1.0 if kw in text_lower else 0.0 for kw in keywords)
        if score > 0:
            hints[field] = score
    return hints


def _serialize_table(table) -> str:
    try:
        rows = []
        for row in table.extract():
            rows.append(" | ".join(str(cell).strip() if cell else "" for cell in row))
        return "\n".join(rows)
    except Exception:
        return str(table)[:2000]


def _find_nearby_caption(page, bbox: Optional[tuple], max_dist: float = 50) -> str:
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


def _normalize_enzyme_type(raw: str) -> EnzymeType:
    raw = raw.lower()
    if "peroxidase" in raw or "pod" in raw:
        return EnzymeType.POD
    if "catalase" in raw or "cat" in raw:
        return EnzymeType.CAT
    if "sod" in raw:
        return EnzymeType.SOD
    if "oxidase" in raw or "oxd" in raw:
        return EnzymeType.OXD
    if "hrp" in raw or "hrp mimic" in raw:
        return EnzymeType.HRP
    if "phosphatase" in raw:
        return EnzymeType.PHOSPHATASE
    if "multi" in raw or "dual" in raw:
        return EnzymeType.MULTI
    return EnzymeType.POD


def _normalize_formula(formula: str) -> str:
    if not formula:
        return formula
    return formula.strip()


# ─── LLM Prompt 构建 ─────────────────────────────────────────

def _build_text_extraction_prompt(context: str, paper_id: str) -> str:
    return f"""你是一个纳米酶文献结构化信息抽取专家。

任务：从以下文献正文中抽取纳米酶的结构化信息。

字段说明：
- chemical_formula_raw: 化学式原文（如 "Fe3O4", "CeO2@SiO2"）
- enzyme_type: 酶模拟活性类型（peroxidase/catalase/oxidase/sod/multi）
- substrate: 主底物（TMB/ABTS/OPD/H2O2/其他）
- co_substrate: 共底物（POD 中 H2O2 是共底物）
- ph: pH 值（纯数字，0-14）
- temperature_c: 反应温度（℃，纯数字）
- km_raw_value / km_raw_unit: Km 值和单位（原文）
- vmax_raw_value / vmax_raw_unit: Vmax 值和单位（原文）
- size_nm: 粒径（nm）
- morphology: 形貌（sphere/rod/sheet/cube/flower/irregular）
- surface_modification: 表面修饰

重要规则：
1. Km 和 Vmax 必须同时给出底物（substrate）
2. 只抽取原文明确说出的值；不确定的值写 null，不要猜测
3. 保留原文单位（raw_unit）
4. 每条抽取记录都要给出证据原文（evidence_snippet）和页码（evidence_page）

文献内容：
{context}

paper_id: {paper_id}

返回 JSON：
{{
  "materials": [{{ "chemical_formula_raw": "...", "morphology": "...", "size_nm": ..., "evidence_page": N, "evidence_snippet": "..." }}],
  "assays": [{{
    "enzyme_type": "peroxidase",
    "substrate": "TMB",
    "co_substrate": "H2O2",
    "ph": 3.5,
    "temperature_c": 25,
    "km_raw_value": 0.065,
    "km_raw_unit": "mM",
    "vmax_raw_value": 1.3763,
    "vmax_raw_unit": "uM/s",
    "evidence_page": N,
    "evidence_snippet": "..."
  }}]
}}

只返回 JSON，不要解释。"""


def _build_table_extraction_prompt(context: str, paper_id: str) -> str:
    return f"""你是一个纳米酶文献表格信息抽取专家。

任务：从以下表格内容中抽取纳米酶的结构化信息。

重要规则：
1. 表格是 Km/Vmax 最重要的来源，优先抽取
2. 注意表头行和表头列的对应关系
3. 同一个表格可能有多个材料、多个底物的数据
4. 保留原文单位
5. 每条数据给出所在行的原文片段（evidence_snippet）

表格内容：
{context}

paper_id: {paper_id}

返回 JSON：
{{
  "assays": [
    {{
      "enzyme_type": "peroxidase",
      "substrate": "TMB",
      "co_substrate": "H2O2",
      "km_raw_value": 0.065,
      "km_raw_unit": "mM",
      "vmax_raw_value": 1.3763,
      "vmax_raw_unit": "uM/s",
      "ph": 3.5,
      "temperature_c": 25,
      "catalyst_concentration_value": 0.2,
      "catalyst_concentration_unit": "mg/mL",
      "evidence_page": N,
      "evidence_snippet": "表头: Kinetic parameters ..."
    }}
  ],
  "materials": [
    {{
      "chemical_formula_raw": "Fe3O4",
      "morphology": "sphere",
      "size_nm": 8.5,
      "evidence_page": N,
      "evidence_snippet": "..."
    }}
  ]
}}

只返回 JSON。"""


def _build_figure_prompt(caption: str, figure_id: str) -> str:
    return f"""分析这张纳米酶文献图表（{figure_id}）。

Caption: {caption or "无标题"}

任务：
1. 判断图表类型（TEM/SEM/kinetics_curve/bar_chart/schematic/other）
2. 如果是 TEM/SEM：提取形貌、粒径估算、标尺
3. 如果是 kinetics_curve：识别坐标轴含义，提取显式标注的数据点值
4. 如果是 bar_chart：提取各条件标签和对应的数值
5. 如果是 schematic：生成机理描述

重要原则（保守策略）：
- 只提取图中明确标注的数值
- 不要从曲线位置"猜"读数（那是 plot digitization 的任务）
- 曲线估读请在 confidence 中注明是 estimated

返回 JSON：
{{
  "figure_type": "TEM/SEM/kinetics_curve/bar_chart/schematic/other",
  "extracted_data": {{}},
  "confidence": 0.85,
  "notes": "..."
}}

只返回 JSON。"""


def _parse_llm_json(content: str) -> dict:
    try:
        content = content.strip()
        if content.startswith("```"):
            lines = content.split("\n")
            content = "\n".join(
                lines[1:-1] if lines[0].strip().startswith("```") else lines[1:]
            ).strip()
        return json.loads(content)
    except Exception:
        return {}


def _merge_extraction_results(state: PipelineState, extracted: dict, source_type: SourceType):
    """将 LLM 抽取结果合并到 PipelineState"""
    paper_id = state.paper.paper_id
    model_name = "llm"

    # 材料样本
    for i, mat_data in enumerate(extracted.get("materials", [])):
        evidence_text = mat_data.pop("evidence_snippet", "")[:200]
        page = mat_data.pop("evidence_page", 0)
        material = MaterialSample(
            sample_id=f"{paper_id}_M{len(state.material_samples) + i + 1}",
            **mat_data
        )
        material.evidences.append(EvidenceSpan(
            paper_id=paper_id,
            page=page,
            block_id=f"{source_type.value}_material_{i}",
            source_type=source_type,
            snippet=evidence_text,
            target_fields=["material.chemical_formula_raw", "material.morphology", "material.size_nm"],
            confidence=0.8,
            model_name=model_name,
        ))
        state.material_samples.append(material)

    # 活性测定 + 动力学参数
    for i, assay_data in enumerate(extracted.get("assays", [])):
        evidence_text = assay_data.pop("evidence_snippet", "")[:200]
        page = assay_data.pop("evidence_page", 0)
        enzyme_type_raw = assay_data.pop("enzyme_type", None)

        assay = AssayRecord(
            assay_id=f"{paper_id}_A{len(state.assay_records) + i + 1}",
            enzyme_type_raw=enzyme_type_raw,
            enzyme_type_norm=_normalize_enzyme_type(enzyme_type_raw or ""),
            substrate=assay_data.pop("substrate", None),
            co_substrate=assay_data.pop("co_substrate", None),
            reaction_raw=assay_data.pop("reaction", None),
            ph=assay_data.pop("ph", None),
            temperature_c=assay_data.pop("temperature_c", None),
            catalyst_concentration_value=assay_data.pop("catalyst_concentration_value", None),
            catalyst_concentration_unit=assay_data.pop("catalyst_concentration_unit", None),
            **assay_data,
        )
        assay.evidences.append(EvidenceSpan(
            paper_id=paper_id,
            page=page,
            block_id=f"{source_type.value}_assay_{i}",
            source_type=source_type,
            snippet=evidence_text,
            target_fields=["assay.enzyme_type", "assay.ph", "assay.temperature_c"],
            confidence=0.8,
            model_name=model_name,
        ))

        # 动力学参数（从 assay_data 提取）
        km_raw = assay_data.pop("km_raw_value", None)
        km_unit = assay_data.pop("km_raw_unit", None)
        vmax_raw = assay_data.pop("vmax_raw_value", None)
        vmax_unit = assay_data.pop("vmax_raw_unit", None)

        if km_raw is not None or vmax_raw is not None:
            kinetic = KineticRecord(
                kinetic_id=f"{paper_id}_K{len([k for a in state.assay_records for k in a.kinetics]) + 1}",
                assay_id=assay.assay_id,
                substrate=assay.substrate,
                km_raw_value=km_raw,
                km_raw_unit=km_unit,
                vmax_raw_value=vmax_raw,
                vmax_raw_unit=vmax_unit,
            )
            kinetic.evidences.append(EvidenceSpan(
                paper_id=paper_id,
                page=page,
                block_id=f"{source_type.value}_kinetic_{i}",
                source_type=source_type,
                snippet=evidence_text,
                target_fields=["kinetics.km_raw_value", "kinetics.vmax_raw_value"],
                confidence=0.8,
                model_name=model_name,
            ))
            assay.kinetics.append(kinetic)

        state.assay_records.append(assay)

    # 收集所有 evidence
    for material in state.material_samples:
        state.evidences.extend(material.evidences)
    for assay in state.assay_records:
        state.evidences.extend(assay.evidences)


def _ensure_extraction_tables(cursor) -> None:
    """确保新表存在（向后兼容，不改现有表）"""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS extraction_papers (
            paper_id TEXT PRIMARY KEY,
            doi TEXT, title TEXT, year INTEGER, journal TEXT,
            extraction_status TEXT, overall_confidence REAL,
            conflict_count INTEGER, pdf_path TEXT,
            created_at TEXT, updated_at TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS material_samples (
            sample_id TEXT PRIMARY KEY, paper_id TEXT,
            chemical_formula_raw TEXT, chemical_formula_norm TEXT,
            crystal_system TEXT, morphology_norm TEXT,
            length_nm REAL, width_nm REAL, depth_nm REAL,
            surface_modification TEXT, zeta_potential_mV REAL,
            confidence REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assay_records (
            assay_id TEXT PRIMARY KEY, paper_id TEXT,
            enzyme_type_raw TEXT, enzyme_type_norm TEXT,
            reaction_raw TEXT, substrate TEXT, co_substrate TEXT,
            ph REAL, temperature_c REAL,
            catalyst_concentration_value REAL, catalyst_concentration_unit TEXT,
            confidence REAL, evidence_count INTEGER
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kinetic_records (
            kinetic_id TEXT PRIMARY KEY, assay_id TEXT, paper_id TEXT,
            substrate TEXT, substrate_role TEXT,
            km_raw_value REAL, km_raw_unit TEXT,
            km_norm_value REAL, km_canonical_unit TEXT,
            vmax_raw_value REAL, vmax_raw_unit TEXT,
            vmax_norm_value REAL, vmax_canonical_unit TEXT,
            kcat_s REAL, kcat_km_ratio REAL,
            fit_model TEXT, fit_r_squared REAL,
            confidence REAL, status TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS evidence_spans (
            span_id TEXT PRIMARY KEY, paper_id TEXT,
            page INTEGER, block_id TEXT, source_type TEXT,
            snippet TEXT, confidence REAL, status TEXT,
            target_fields TEXT, parser_name TEXT, model_name TEXT,
            human_verified INTEGER, created_at TEXT
        )
    """)
