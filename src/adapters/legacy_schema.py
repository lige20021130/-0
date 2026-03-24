"""
将 LangGraph PipelineState（规范化对象）转为 database_agent / papers 表使用的 legacy dict。

字段命名与 text_mining_agent 输出及 SQLiteSaveTool 期望保持一致。
"""
from __future__ import annotations

from typing import Any, Optional

from src.models.data_models import PipelineState, ExtractionStatus


def pipeline_state_to_legacy_paper_dict(state: PipelineState) -> dict[str, Any]:
    """
    将 PipelineState 转为与 `run_full_pipeline` 最终 `paper_data.model_dump()` 同构的 dict，
    便于复用 `database_agent.run_database_save` 或导出 Excel。

    若某类记录在规范化模型中缺失，对应键为空或默认。
    """
    paper = state.paper
    paper_id = paper.paper_id

    nanozyme: dict[str, Any] = {}
    if state.material_samples:
        m = state.material_samples[0]
        nanozyme = {
            "nanozyme_type": m.chemical_formula_raw or m.chemical_formula_norm,
            "composition": m.chemical_formula_raw or m.chemical_formula_norm,
            "size_nm": m.length_nm or m.width_nm or m.depth_nm,
            "size_range": m.size_range_text,
            "morphology": (m.morphology_norm or m.morphology_raw or "") or None,
            "surface_modification": m.surface_modification,
            "crystal_structure": m.crystal_system or m.crystal_form,
        }

    synthesis: dict[str, Any] = {}
    if state.synthesis_records:
        s = state.synthesis_records[0]
        synthesis = {
            "method": s.method_norm or s.method_raw,
            "precursors": list(s.precursors or []),
            "temperature_celsius": s.temperature_c,
            "reaction_time_h": s.reaction_time_h,
            "solvent": s.solvent,
            "additional_conditions": s.additional_conditions,
        }

    kinetics: list[dict[str, Any]] = []
    for assay in state.assay_records:
        for kin in assay.kinetics:
            km = kin.km_norm_value if kin.km_norm_value is not None else kin.km_raw_value
            vmax = kin.vmax_norm_value if kin.vmax_norm_value is not None else kin.vmax_raw_value
            kinetics.append({
                "substrate": kin.substrate or assay.substrate,
                "km_mM": km,
                "vmax_uM_s": vmax,
                "kcat_s": kin.kcat_s,
                "optimal_ph": assay.ph,
                "optimal_temp_celsius": assay.temperature_c,
                "enzyme_mimicking": (assay.enzyme_type_norm.value if hasattr(assay.enzyme_type_norm, "value") else str(assay.enzyme_type_norm or assay.enzyme_type_raw or "")) or None,
                "source": "langgraph_adapter",
                "conflict_status": "ok",
                "conflict_note": None,
            })

    application: dict[str, Any] = {}
    if state.assay_records:
        a = state.assay_records[0]
        application = {
            "application_field": None,
            "detection_target": a.substrate,
            "lod_nM": None,
            "linear_range": None,
            "sample_matrix": a.sample_matrix,
            "in_vivo_vitro": None,
        }

    st = paper.extraction_status
    extraction_status = st.value if isinstance(st, ExtractionStatus) else str(st)

    # LangGraph 运行时代码可能写入 conflict_count；模型上仅有 conflicts 列表，二者兼容
    conflict_n = getattr(state, "conflict_count", None)
    if conflict_n is None:
        conflict_n = len(state.conflicts or [])

    return {
        "paper_id": paper_id,
        "pdf_path": paper.pdf_path or "",
        "title": paper.title,
        "authors": list(paper.authors or []),
        "year": paper.year,
        "journal": paper.journal,
        "doi": paper.doi,
        "pmid": paper.pmid,
        "abstract": None,
        "nanozyme": nanozyme,
        "synthesis": synthesis,
        "kinetics": kinetics,
        "application": application,
        "figures": [],
        "extraction_status": extraction_status,
        "extraction_notes": f"langgraph_adapter conflict_count={conflict_n}",
        "overall_confidence": state.get_confidence(),
        "conflict_count": conflict_n,
        "db_saved": False,
    }
