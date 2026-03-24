"""
纳米酶文献结构化提取系统 — 核心数据模型

设计原则（Schema-first, Evidence-first）：
1. 所有数值同时保存 raw_value / raw_unit 和 normalized_value / canonical_unit
2. 每个字段必须绑定 EvidenceSpan（page + block_id + bbox + snippet + confidence）
3. Km/Vmax 挂在 AssayRecord + KineticRecord 上，不是 material-level
4. 所有字段带 status，区分 reported / normalized / inferred / estimated / conflicted / not_reported
5. 底层存规范化对象，导出时再拍平成训练宽表
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# ═══════════════════════════════════════════════════════════════
#  枚举定义
# ═══════════════════════════════════════════════════════════════

class SourceType(str, Enum):
    """证据来源类型"""
    TEXT = "text"               # 正文段落
    TABLE = "table"             # 表格（含补充材料）
    FIGURE_CAPTION = "figure_caption"  # 图表标题
    FIGURE_IMAGE = "figure_image"      # 图表图像（VLM 推断）
    PLOT_DIGITIZATION = "plot_digitization"  # 图表数字化
    INFERENCE = "inference"     # 上下文推断
    SUPPLEMENTARY = "supplementary"  # 补充材料


class ExtractionStatus(str, Enum):
    """抽取状态"""
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"
    SKIPPED = "skipped"
    REVIEW_REQUIRED = "review_required"  # 需人工复核


class EvidenceStatus(str, Enum):
    """证据/字段状态"""
    EXPLICIT = "explicit"       # 原文明确给出
    NORMALIZED = "normalized"   # 归一化后的值
    INFERRED = "inferred"        # 从上下文推断
    ESTIMATED = "estimated"     # 曲线估读 / VLM 估算（高风险）
    CONFLICTED = "conflicted"    # 多来源冲突
    NOT_REPORTED = "not_reported"  # 原文未提及
    UNCERTAIN = "uncertain"     # 无法确定


class EnzymeType(str, Enum):
    """酶模拟活性类型（归一化枚举）"""
    POD = "peroxidase"          # POD / peroxidase-like
    CAT = "catalase"            # CAT / catalase-like
    SOD = "superoxide_dismutase"  # SOD / SOD-like
    OXD = "oxidase"             # OXD / oxidase-like
    HRP = "hrp_mimic"           # HRP 模拟物
    PHOSPHATASE = "phosphatase"
    GLUCOSIDASE = "glucosidase"
    ESTERASE = "esterase"
    MULTI = "multi_activity"    # 多活性


class CatalystForm(str, Enum):
    """催化剂形态"""
    FREE_NANOPARTICLES = "free_nanoparticles"
    IMMOBILIZED = "immobilized"
    FILM = "film"
    HYDROGEL = "hydrogel"
    AEROGEL = "aerogel"
    SINGLE_ATOM = "single_atom"
    HYBRID = "hybrid"


# ═══════════════════════════════════════════════════════════════
#  证据片段（所有字段的溯源基础）
# ═══════════════════════════════════════════════════════════════

class EvidenceSpan(BaseModel):
    """单个证据片段——每个抽取字段必须至少绑定一个"""
    span_id: str = Field(default_factory=lambda: hashlib.md4().hexdigest()[:12])

    # 定位信息
    paper_id: str
    page: int = Field(ge=0, description="页码（0-based）")
    block_id: Optional[str] = Field(
        default=None,
        description="解析器产出的 block ID，如 'table_3_cell_2_1'"
    )
    bbox: Optional[tuple[float, float, float, float]] = Field(
        default=None,
        description="边界框 (x0, y0, x1, y1)，相对于页面尺寸"
    )
    xpath: Optional[str] = Field(
        default=None,
        description="PDF 结构 xpath，用于精确定位"
    )

    # 来源类型
    source_type: SourceType = SourceType.TEXT
    is_supplementary: bool = False

    # 文本内容
    snippet: str = Field(description="原文片段（截取，含上下文）")
    raw_text: Optional[str] = Field(default=None, description="原始未处理的文本")

    # 关联字段
    target_fields: list[str] = Field(
        default_factory=list,
        description="本证据支撑的字段名列表，如 ['kinetics.km_mM', 'kinetics.vmax_mM_s']"
    )

    # 置信度
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    # 元数据
    parser_name: Optional[str] = Field(default=None, description="来源解析器")
    model_name: Optional[str] = Field(default=None, description="若由 LLM 推断，模型名")
    prompt_hash: Optional[str] = Field(default=None, description="LLM prompt 的 hash")
    extracted_at: datetime = Field(default_factory=datetime.now)

    # 人工复核
    human_verified: bool = False
    human_note: Optional[str] = None

    def to_citation(self) -> str:
        """生成简短引用格式"""
        src = {
            SourceType.TEXT: "正文",
            SourceType.TABLE: "表格",
            SourceType.FIGURE_CAPTION: "图注",
            SourceType.FIGURE_IMAGE: "图表",
            SourceType.PLOT_DIGITIZATION: "数字化",
            SourceType.INFERENCE: "推断",
            SourceType.SUPPLEMENTARY: "补充材料",
        }.get(self.source_type, "未知")
        return f"[P{self.page + 1}] {src}: {self.snippet[:60]}..."


# ═══════════════════════════════════════════════════════════════
#  规范化对象：Paper（文献）
# ═══════════════════════════════════════════════════════════════

class Paper(BaseModel):
    """文献元数据"""
    paper_id: str = Field(description="唯一ID，优先用 DOI 标准化格式：10.xxxx/xxxxxx")
    doi: Optional[str] = Field(default=None)
    pmid: Optional[str] = None
    pmcid: Optional[str] = None

    title: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    year: Optional[int] = Field(default=None, ge=1990, le=2030)
    journal: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    pages: Optional[str] = None

    # PDF / 全文
    pdf_path: Optional[str] = None
    pdf_hash: Optional[str] = Field(default=None, description="SHA256 of PDF content")
    source_url: Optional[str] = None

    # 来源 connector
    source_connector: Literal["upload", "openalex", "crossref", "europe_pmc", "wos", "manual"] = "upload"
    license_type: Optional[str] = Field(default=None, description="open access / CC-BY / restricted")

    # 抽取元数据
    extraction_status: ExtractionStatus = ExtractionStatus.PENDING
    extraction_version: Optional[str] = Field(default=None, description="schema/pipeline version")
    overall_confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    conflict_count: int = 0

    # 时间戳
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    extraction_completed_at: Optional[datetime] = None

    # 关联对象（运行时填充，不持久化到 Paper 表）
    material_samples: list[MaterialSample] = Field(default_factory=list, exclude=True)
    evidences: list[EvidenceSpan] = Field(default_factory=list, exclude=True)

    @field_validator("paper_id", mode="before")
    @classmethod
    def _normalize_paper_id(cls, v: str) -> str:
        v = v.strip()
        # 如果传入的是路径，提取文件名
        if "/" in v or "\\" in v:
            v = Path(v).stem
        return v

    def __hash__(self):
        return hash(self.paper_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：MaterialSample（纳米酶材料样本）
# ═══════════════════════════════════════════════════════════════

class MaterialSample(BaseModel):
    """
    纳米酶材料样本

    注意：同一篇 paper 可能有多个材料样本（如对比实验），
    每个样本独立一条记录。
    """
    sample_id: str = Field(
        default_factory=lambda: f"M_{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:8]}",
        description="paper_id + 序号，格式：{paper_id}_M{idx}"
    )

    # ── 化学信息 ──
    chemical_formula_raw: Optional[str] = Field(
        default=None,
        description="原始化学式，如 'Fe3O4' 或 'Fe3O4@SiO2'"
    )
    chemical_formula_norm: Optional[str] = Field(
        default=None,
        description="规范化化学式，如 'Fe₃O₄'"
    )
    composition_notes: Optional[str] = Field(
        default=None,
        description="混合组成、合金比例等备注"
    )

    # ── 结构信息 ──
    crystal_system: Optional[str] = Field(
        default=None,
        description="晶体结构：spinel, wurtzite, cubic, amorphous..."
    )
    crystal_form: Optional[str] = Field(
        default=None,
        description="晶型：alpha-Fe2O3, gamma-Fe2O3..."
    )
    surface_modification: Optional[str] = Field(
        default=None,
        description="表面修饰（注意：不是合成中的聚合物！）"
    )

    # ── 形貌与尺寸 ──
    morphology_raw: Optional[str] = Field(
        default=None,
        description="原始形貌描述，如 'nanospheres', 'nanorods'"
    )
    morphology_norm: Optional[Literal["sphere", "rod", "sheet", "cube", "flower", "wire", "cluster", "irregular"]] = None
    length_nm: Optional[float] = Field(default=None, ge=0, description="长度 nm")
    length_max_nm: Optional[float] = Field(default=None, ge=0, description="长度上限 nm（范围时）")
    width_nm: Optional[float] = Field(default=None, ge=0, description="宽度 nm")
    width_max_nm: Optional[float] = Field(default=None, ge=0, description="宽度上限 nm（范围时）")
    depth_nm: Optional[float] = Field(default=None, ge=0, description="厚度 nm")
    size_range_text: Optional[str] = Field(
        default=None,
        description="文本范围描述，如 '10–20 nm'（当数值不精确时）"
    )
    size_distribution: Optional[str] = Field(
        default=None,
        description="粒径分布描述，如 'narrow', 'broad', 'bimodal'"
    )

    # ── 物理化学性质 ──
    zeta_potential_mV: Optional[float] = None
    bet_surface_area_m2_g: Optional[float] = Field(default=None, ge=0)
    isoelectric_point: Optional[float] = Field(default=None, ge=0, le=14)

    # ── 形态 ──
    catalyst_form: CatalystForm = CatalystForm.FREE_NANOPARTICLES

    # ── 证据与状态 ──
    evidences: list[EvidenceSpan] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    def __hash__(self):
        return hash(self.sample_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：SynthesisRecord（合成记录）
# ═══════════════════════════════════════════════════════════════

class SynthesisRecord(BaseModel):
    """合成方法记录（可有多条，如对比不同条件）"""
    synthesis_id: str = Field(
        default_factory=lambda: f"S_{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:8]}",
        description="格式：{paper_id}_S{idx}"
    )

    # ── 合成方法 ──
    method_raw: Optional[str] = Field(default=None, description="原始方法描述")
    method_norm: Optional[str] = Field(
        default=None,
        description="规范化方法：hydrothermal, coprecipitation, sol-gel, thermal_decomposition..."
    )
    temperature_c: Optional[float] = Field(default=None, description="反应温度（℃）")
    reaction_time_h: Optional[float] = Field(default=None, ge=0, description="反应时间（h）")
    pressure_atm: Optional[float] = Field(default=None, ge=0, description="压力（atm）")

    # ── 前驱体与试剂 ──
    precursors: list[str] = Field(default_factory=list, description="前驱体列表")
    solvent: Optional[str] = Field(default=None)
    surfactants: list[str] = Field(default_factory=list, description="表面活性剂（非表面修饰！）")
    polymers: list[str] = Field(default_factory=list, description="合成用聚合物（注意区分表面修饰）")
    reducing_agents: list[str] = Field(default_factory=list, description="还原剂")

    # ── 附加条件 ──
    ph_during_synthesis: Optional[float] = Field(default=None, ge=0, le=14)
    atmosphere: Optional[str] = Field(default=None, description="N2, air, argon...")
    additional_conditions: Optional[str] = None

    # ── 证据 ──
    evidences: list[EvidenceSpan] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    def __hash__(self):
        return hash(self.synthesis_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：CharacterizationRecord（表征记录）
# ═══════════════════════════════════════════════════════════════

class CharacterizationRecord(BaseModel):
    """材料表征记录（可有多条，分别对应不同表征手段）"""
    characterization_id: str = Field(
        default_factory=lambda: f"C_{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:8]}",
        description="格式：{paper_id}_C{idx}"
    )

    technique: Literal["TEM", "SEM", "HRTEM", "AFM", "XRD", "XPS", "FTIR", "Raman",
                       "DLS", "zeta", "BET", "UV-vis", "Magnetism", "other"] = "TEM"

    # 具体测量值
    measured_value: Optional[float] = None
    measured_unit: Optional[str] = None
    normalized_value: Optional[float] = Field(default=None, description="归一化到标准单位后的值")
    canonical_unit: Optional[str] = None

    # 描述性字段
    description: Optional[str] = None
    key_observation: Optional[str] = Field(default=None, description="关键观察结论")

    # 关联材料
    target_samples: list[str] = Field(default_factory=list, description="关联的 sample_id 列表")

    # 证据
    evidences: list[EvidenceSpan] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    def __hash__(self):
        return hash(self.characterization_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：AssayRecord（活性测定记录）
# ═══════════════════════════════════════════════════════════════

class AssayRecord(BaseModel):
    """
    催化活性测定记录

    关键设计：这是 Km/Vmax 的直接父级，
    必须和 substrate + co_substrate + reaction 一起才算完整。
    """
    assay_id: str = Field(
        default_factory=lambda: f"A_{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:8]}",
        description="格式：{paper_id}_A{idx}"
    )

    # ── 活性类型 ──
    enzyme_type_raw: Optional[str] = Field(default=None, description="原文描述，如 'peroxidase-like activity'")
    enzyme_type_norm: EnzymeType = EnzymeType.POD  # 默认 peroxidase

    # ── 反应体系 ──
    reaction_raw: Optional[str] = Field(
        default=None,
        description="原文反应描述，如 'TMB + H2O2 → oxidized TMB'"
    )
    substrate: Optional[str] = Field(
        default=None,
        description="主底物，如 'TMB', 'ABTS', 'OPD'"
    )
    substrate_formula: Optional[str] = None
    co_substrate: Optional[str] = Field(
        default=None,
        description="共底物，如 'H2O2'（POD 中 H2O2 是共底物）"
    )
    co_substrate_conc_raw: Optional[str] = Field(default=None, description="共底物浓度原文")
    co_substrate_conc_mM: Optional[float] = Field(default=None, ge=0)

    # ── 反应条件 ──
    ph: Optional[float] = Field(default=None, ge=0, le=14, description="pH 值")
    temperature_c: Optional[float] = Field(default=None, ge=0, le=200, description="反应温度（℃）")
    buffer: Optional[str] = Field(default=None, description="缓冲液，如 'Citrate-Phosphate Buffer'")
    incubation_time_s: Optional[float] = Field(default=None, ge=0, description="反应时间（s）")

    # ── 催化剂浓度 ──
    catalyst_concentration_raw: Optional[str] = Field(default=None)
    catalyst_concentration_value: Optional[float] = None
    catalyst_concentration_unit: Literal["mg/mL", "μg/mL", "g/L", "nM", "μM", "mg/L"] = "mg/mL"

    # ── 检测方法 ──
    detection_method: Optional[str] = Field(
        default=None,
        description="检测方法：spectrophotometry, fluorometry, electrochemical..."
    )
    detection_wavelength_nm: Optional[int] = Field(default=None, ge=200, le=1000)
    readout: Optional[str] = Field(default=None, description="读数方式：absorbance, fluorescence intensity...")

    # ── 应用实验条件（检测生物分子时）──
    sample_matrix: Optional[str] = Field(
        default=None,
        description="样品基质：serum, urine, water, fruit_juice..."
    )
    interference_ions: list[str] = Field(default_factory=list, description="干扰离子测试")

    # ── 关联 ──
    target_samples: list[str] = Field(default_factory=list, description="关联的 sample_id")

    # ── 动力学数据（子级）──
    kinetics: list[KineticRecord] = Field(default_factory=list)

    # ── 证据 ──
    evidences: list[EvidenceSpan] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    @field_validator("enzyme_type_raw", mode="before")
    @classmethod
    def _normalize_enzyme_type(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        v = v.lower().strip()
        # 归一化各种写法
        mapping = {
            "peroxidase": "peroxidase",
            "peroxidase-like": "peroxidase",
            "pod-like": "peroxidase",
            "pod activity": "peroxidase",
            "catalase": "catalase",
            "catalase-like": "catalase",
            "cat activity": "catalase",
            "sod": "superoxide_dismutase",
            "sod-like": "superoxide_dismutase",
            "oxidase": "oxidase",
            "oxidase-like": "oxidase",
        }
        for key, val in mapping.items():
            if key in v:
                return v  # 保留原文
        return v

    def __hash__(self):
        return hash(self.assay_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：KineticRecord（动力学参数记录）
# ═══════════════════════════════════════════════════════════════

class KineticRecord(BaseModel):
    """
    动力学参数记录

    关键设计原则：
    - Km 和 Vmax 必须同时携带 substrate 和 unit
    - Km 挂在 AssayRecord + Substrate 上，不是 material-level
    - 必须有 raw 和 normalized 两个版本
    """
    kinetic_id: str = Field(
        default_factory=lambda: f"K_{hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:8]}",
        description="格式：{paper_id}_K{idx}"
    )

    # ── 父级引用 ──
    assay_id: Optional[str] = Field(default=None, description="关联的 assay_id")
    substrate: Optional[str] = Field(
        default=None,
        description="对应的底物（Km/Vmax 属于哪个底物的反应）"
    )
    substrate_role: Literal["primary", "co-substrate", "inhibitor"] = "primary"

    # ── Km ──
    km_raw_value: Optional[float] = Field(default=None, ge=0)
    km_raw_unit: Optional[str] = Field(default=None, description="原文单位，如 'μM', 'mM'")
    km_norm_value: Optional[float] = Field(
        default=None, ge=0,
        description="归一化到 mM 后的值"
    )
    km_canonical_unit: str = "mM"  # 统一用 mM

    # ── Vmax ──
    vmax_raw_value: Optional[float] = Field(default=None, ge=0)
    vmax_raw_unit: Optional[str] = Field(default=None, description="原文单位")
    vmax_norm_value: Optional[float] = Field(default=None, ge=0)
    vmax_canonical_unit: str = "μM/s"  # 统一用 μM/s

    # ── 其他动力学参数 ──
    kcat_s: Optional[float] = Field(default=None, ge=0, description="催化常数（s⁻¹）")
    kcat_km_ratio: Optional[float] = Field(default=None, ge=0, description="Kcat/Km（特异性常数）")
    ki_uM: Optional[float] = Field(default=None, ge=0, description="抑制常数 Ki（μM）")
    turnover_number: Optional[float] = Field(default=None, ge=0)

    # ── 拟合信息 ──
    fit_model: Optional[Literal["michaelis_menten", "lineweaver_burk", "eadie_hofstee",
                                "direct_linear", "nonlinear_regression", "other"]] = None
    fit_r_squared: Optional[float] = Field(default=None, ge=0, le=1)
    substrate_conc_range_raw: Optional[str] = Field(
        default=None,
        description="底物浓度范围原文，如 '0.01–2 mM'"
    )

    # ── 稳定性参数 ──
    km_app: Optional[float] = Field(default=None, ge=0, description="表观 Km（变构酶等）")
    vmax_app: Optional[float] = Field(default=None, ge=0, description="表观 Vmax")

    # ── 证据 ──
    evidences: list[EvidenceSpan] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    status: EvidenceStatus = EvidenceStatus.EXPLICIT

    @model_validator(mode="after")
    def _check_km_or_vmax(self) -> "KineticRecord":
        """至少要有一个动力学参数"""
        if self.km_raw_value is None and self.vmax_raw_value is None:
            # 不是错误，只是记录这种状态
            pass
        return self

    def __hash__(self):
        return hash(self.kinetic_id)


# ═══════════════════════════════════════════════════════════════
#  规范化对象：ExtractionRun（抽取运行记录）
# ═══════════════════════════════════════════════════════════════

class ExtractionRun(BaseModel):
    """每次抽取运行的元数据——用于可复现性和成本分析"""
    run_id: str = Field(default_factory=lambda: hashlib.md5(str(datetime.now()).encode()).hexdigest()[:16])
    paper_id: str
    run_number: int = Field(ge=1, description="同一 paper 的第几次运行")

    # 版本追踪
    schema_version: str = "1.0.0"
    pipeline_version: str = "1.0.0"
    parser_version: Optional[str] = None
    model_alias: Optional[str] = Field(default=None, description="LiteLLM 别名：extract_fast / extract_strong ...")
    prompt_version: Optional[str] = None

    # 成本与性能
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0

    # 覆盖率
    fields_extracted: int = 0
    fields_total: int = 0
    evidence_count: int = 0
    conflict_count: int = 0

    # 错误与回退
    parser_used: Optional[str] = None
    fallback_from: Optional[str] = Field(default=None, description="从哪个解析器回退")
    fallback_to: Optional[str] = Field(default=None, description="回退到哪个解析器")
    error_code: Optional[str] = None
    crashed: bool = False

    # 状态
    status: Literal["success", "partial", "failed", "review_required"] = "success"
    started_at: datetime = Field(default_factory=datetime.now)
    finished_at: Optional[datetime] = None

    def __hash__(self):
        return hash(self.run_id)


# ═══════════════════════════════════════════════════════════════
#  兼容层：旧代码使用的类名（必须在 PipelineState 之前定义）
# ═══════════════════════════════════════════════════════════════

class AgentStatus(str, Enum):
    """Agent 运行状态（兼容旧代码）"""
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"
    SKIPPED = "skipped"
    REVIEW_REQUIRED = "review_required"


class ConflictStatus(str, Enum):
    """冲突状态别名（兼容旧代码）"""
    NO_CONFLICT = "no_conflict"
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    MANUAL_REVIEW = "manual_review"


# FigureResult：图表解析结果
class FigureResult(BaseModel):
    """图表解析结果（兼容 vision_analyst_agent）"""
    figure_id: str = Field(default_factory=lambda: hashlib.md5(str(datetime.now()).hexdigest()[:8]).hexdigest()[:8])
    figure_caption: Optional[str] = None
    figure_type: Optional[str] = None   # SEM / TEM / kinetics / bar_chart / mechanism / ...
    page: int = 0
    block_id: Optional[str] = None
    x_data: list[float] = Field(default_factory=list)
    y_data: list[float] = Field(default_factory=list)
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    description: Optional[str] = None
    confidence: float = 0.0


class AgentRunState(BaseModel):
    """单个 Agent 的运行状态（兼容旧 orchestrator）"""
    agent_name: str
    status: AgentStatus = AgentStatus.PENDING
    message: Optional[str] = None
    progress: int = 0
    error: Optional[str] = None
    skill_used: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class PaperExtraction(BaseModel):
    """文献整体抽取结果容器（兼容旧 orchestrator）"""
    paper_id: str
    pdf_path: str
    # 文献元数据
    title: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    year: Optional[int] = None
    journal: Optional[str] = None
    doi: Optional[str] = None
    pmid: Optional[str] = None
    abstract: Optional[str] = None
    keywords: list[str] = Field(default_factory=list)
    # 纳米酶扁平字段（直接存储）
    nanozyme_name: Optional[str] = None
    nanozyme_type: Optional[str] = None
    chemical_composition: Optional[str] = None
    morphology: Optional[str] = None
    size_nm: Optional[float] = None
    synthesis_method: Optional[str] = None
    substrate: Optional[str] = None
    km_value: Optional[float] = None
    km_unit: Optional[str] = None
    vmax_value: Optional[float] = None
    vmax_unit: Optional[str] = None
    enzyme_activities: list[str] = Field(default_factory=list)
    # 嵌套子对象（orchestrator 写入，兼容旧类名别名）
    nanozyme: Optional[Any] = None       # NanozymeInfo = MaterialSample
    synthesis: Optional[Any] = None      # SynthesisInfo = SynthesisRecord
    kinetics: list[Any] = Field(default_factory=list)   # list[KineticParams]
    application: Optional[Any] = None    # ApplicationInfo = AssayRecord
    figures: list[Any] = Field(default_factory=list)    # list[FigureResult]
    # 状态与审计
    extraction_status: str = "pending"
    extraction_version: Optional[str] = None
    extraction_notes: Optional[str] = None
    overall_confidence: float = 0.0
    conflict_count: int = 0
    db_saved: bool = False
    created_at: Optional[datetime] = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = None


# 类型别名（旧类名 → 新类名，在 PipelineState 之后也可以引用）
NanozymeInfo = MaterialSample
SynthesisInfo = SynthesisRecord
KineticParams = KineticRecord
ApplicationInfo = AssayRecord


# ═══════════════════════════════════════════════════════════════
#  全局流水线状态（LangGraph State）
# ═══════════════════════════════════════════════════════════════

class PipelineState(BaseModel):
    """
    LangGraph 流水线状态

    这就是规划书中说的"有状态抽取流水线"：
    - 所有中间结果都保存在 state 里
    - 可中断、可回放、可 human-in-the-loop
    """
    # ── 顶层标识 ──
    pipeline_id: str
    paper_id: str
    run_id: str = ""  # 由 create_pipeline 自动填充
    overall_status: AgentStatus = AgentStatus.PENDING  # 旧 orchestrator 用

    # ── 核心数据 ──
    paper: Paper = Field(default_factory=lambda: Paper(paper_id=""))
    material_samples: list[MaterialSample] = Field(default_factory=list)
    synthesis_records: list[SynthesisRecord] = Field(default_factory=list)
    characterization_records: list[CharacterizationRecord] = Field(default_factory=list)
    assay_records: list[AssayRecord] = Field(default_factory=list)
    extraction_runs: list[ExtractionRun] = Field(default_factory=list)

    # ── 所有证据（统一管理）──
    evidences: list[EvidenceSpan] = Field(default_factory=list)

    # ── 流水线状态 ──
    current_step: str = "ingestion"
    completed_steps: list[str] = Field(default_factory=list)
    failed_step: Optional[str] = None

    # ── 冲突裁决 ──
    conflicts: list[ConflictRecord] = Field(default_factory=list)
    adjudication_notes: Optional[str] = None

    # ── 解析中间结果 ──
    parsed_document: Optional[dict] = Field(default=None, exclude=True, description="解析器原始输出（不持久化）")
    candidate_blocks: list[CandidateBlock] = Field(default_factory=list, exclude=True)

    # ── WebSocket 推送用 ──
    agents: Optional[dict[str, "AgentRunState"]] = None  # 旧 orchestrator 用
    agent_status: dict[str, str] = Field(default_factory=dict)
    progress: int = Field(default=0, ge=0, le=100)
    message: Optional[str] = None

    # ── 审计字段 ──
    trace_id: str = Field(default_factory=lambda: hashlib.md5(str(datetime.now()).encode()).hexdigest()[:12])
    created_at: datetime = Field(default_factory=datetime.now)

    def __init__(self, **data):
        # 自动从 pipeline_id 派生 run_id（兼容旧 orchestrator）
        if "run_id" not in data or not data["run_id"]:
            data["run_id"] = data.get("pipeline_id", "")
        super().__init__(**data)

    def add_evidence(self, evidence: EvidenceSpan) -> None:
        self.evidences.append(evidence)

    def get_evidences_for_field(self, field_path: str) -> list[EvidenceSpan]:
        """获取支撑某字段的所有证据"""
        return [e for e in self.evidences if field_path in e.target_fields]

    def get_confidence(self) -> float:
        """计算整体置信度"""
        all_confidences = [
            s.confidence for s in self.material_samples
        ] + [
            r.confidence for r in self.assay_records
        ] + [
            e.confidence for e in self.evidences
        ]
        if not all_confidences:
            return 0.0
        return sum(all_confidences) / len(all_confidences)


# ═══════════════════════════════════════════════════════════════
#  辅助模型
# ═══════════════════════════════════════════════════════════════

class ConflictRecord(BaseModel):
    """冲突记录——正文/表格/图表数据不一致时生成"""
    conflict_id: str = Field(default_factory=lambda: hashlib.md4().hexdigest()[:8])
    field_path: str = Field(description="冲突的字段路径，如 'kinetics.km_mM'")

    # 冲突来源
    source_a: EvidenceSpan
    source_b: EvidenceSpan

    # 值
    value_a: Any
    value_b: Any
    value_unit_a: Optional[str] = None
    value_unit_b: Optional[str] = None

    # 裁决结果
    winner: Literal["a", "b", "null", "averaged"] = "null"
    winning_value: Optional[Any] = None
    winning_source: Optional[str] = None
    adjudication_reason: Optional[str] = None

    # 优先级规则（系统默认，可被人工覆盖）
    default_priority: list[SourceType] = Field(
        default=[
            SourceType.TABLE,
            SourceType.FIGURE_CAPTION,
            SourceType.TEXT,
            SourceType.FIGURE_IMAGE,
            SourceType.PLOT_DIGITIZATION,
            SourceType.INFERENCE,
        ]
    )
    human_override: bool = False

    def resolve(self, winner: Literal["a", "b", "null"], reason: str) -> None:
        self.winner = winner
        self.adjudication_reason = reason
        self.human_override = True


class CandidateBlock(BaseModel):
    """
    候选证据块——parser 切分后，送给 LLM 抽取前的中间状态

    这是 Parser-first, LLM-second 原则的体现：
    先由解析器做候选召回，再把"可能含目标字段"的块发给模型。
    """
    block_id: str
    page: int
    block_type: Literal["paragraph", "table", "figure_caption", "figure_image", "heading", "list"]
    content: str  # 文本内容，或表格的 HTML/CSV 序列化
    bbox: Optional[tuple[float, float, float, float]] = None

    # 字段命中分数（BM25/关键词粗筛）
    field_hints: dict[str, float] = Field(
        default_factory=dict,
        description="字段名 -> 命中分数，LLM 抽取前由规则/检索初步打分"
    )
    priority_score: float = Field(
        default=0.0,
        description="综合优先级分数（字段命中 + 位置权重）"
    )

    # 解析器信息
    parser_name: str = "unknown"
    confidence: float = 1.0

    class Config:
        arbitrary_types_allowed = True


# ═══════════════════════════════════════════════════════════════
#  导出视图（Flat / 宽表）
# ═══════════════════════════════════════════════════════════════

class FlatExportRecord(BaseModel):
    """
    平面导出记录——用于训练数据、CSV 导出、数据库宽表

    一条 record = 一篇 paper × 一个 material × 一个 assay × 一个底物
    """
    # Paper 级别
    paper_id: str
    doi: Optional[str] = None
    title: Optional[str] = None
    year: Optional[int] = None
    journal: Optional[str] = None

    # Material 级别
    chemical_formula: Optional[str] = None
    crystal_system: Optional[str] = None
    morphology: Optional[str] = None
    length_nm: Optional[float] = None
    width_nm: Optional[float] = None
    surface_coating: Optional[str] = None
    polymer_in_synthesis: Optional[str] = None
    surfactant_in_synthesis: Optional[str] = None

    # Assay 级别
    enzyme_type: Optional[str] = None
    reaction: Optional[str] = None
    substrate: Optional[str] = None
    co_substrate: Optional[str] = None
    co_substrate_conc_mM: Optional[float] = None
    ph: Optional[float] = None
    temperature_c: Optional[float] = None
    catalyst_concentration_mg_mL: Optional[float] = None
    buffer: Optional[str] = None

    # Kinetic 级别
    km_mM: Optional[float] = None
    km_confidence: Optional[float] = None
    km_source: Optional[str] = None
    km_page: Optional[int] = None

    vmax_uM_s: Optional[float] = None
    vmax_confidence: Optional[float] = None
    vmax_source: Optional[str] = None
    vmax_page: Optional[int] = None

    kcat_s: Optional[float] = None
    fit_model: Optional[str] = None

    # 证据质量
    evidence_count: int = 0
    has_text_evidence: bool = False
    has_table_evidence: bool = False
    has_figure_evidence: bool = False
    has_conflict: bool = False
    overall_confidence: float = 0.0

    # 元数据
    extraction_status: str = "pending"
    human_reviewed: bool = False
    extraction_version: Optional[str] = None

    @classmethod
    def from_pipeline_state(
        cls,
        state: PipelineState,
        material: MaterialSample,
        assay: AssayRecord,
        kinetic: Optional[KineticRecord] = None,
    ) -> "FlatExportRecord":
        """从规范化对象构建导出记录"""
        evidence_map: dict[str, list[EvidenceSpan]] = {}
        for ev in state.evidences:
            for field in ev.target_fields:
                evidence_map.setdefault(field, []).append(ev)

        def get_evidence(field: str) -> tuple[Optional[EvidenceSpan], bool, bool, bool]:
            spans = evidence_map.get(field, [])
            if not spans:
                return None, False, False, False
            sp = spans[0]
            has_t = any(e.source_type == SourceType.TEXT for e in spans)
            has_tbl = any(e.source_type == SourceType.TABLE for e in spans)
            has_fig = any(e.source_type in (SourceType.FIGURE_IMAGE, SourceType.PLOT_DIGITIZATION) for e in spans)
            return sp, has_t, has_tbl, has_fig

        km_ev, has_t, has_tbl, has_fig = get_evidence("km_norm_value")
        vmax_ev, *_ = get_evidence("vmax_norm_value")

        return cls(
            paper_id=state.paper.paper_id,
            doi=state.paper.doi,
            title=state.paper.title,
            year=state.paper.year,
            journal=state.paper.journal,
            chemical_formula=material.chemical_formula_raw,
            crystal_system=material.crystal_system,
            morphology=material.morphology_raw,
            length_nm=material.length_nm,
            width_nm=material.width_nm,
            surface_coating=material.surface_modification,
            polymer_in_synthesis="; ".join(material.synthesis_records[0].polymers) if material.synthesis_records else None,
            surfactant_in_synthesis="; ".join(material.synthesis_records[0].surfactants) if material.synthesis_records else None,
            enzyme_type=assay.enzyme_type_norm.value if assay.enzyme_type_norm else assay.enzyme_type_raw,
            reaction=assay.reaction_raw,
            substrate=assay.substrate,
            co_substrate=assay.co_substrate,
            co_substrate_conc_mM=assay.co_substrate_conc_mM,
            ph=assay.ph,
            temperature_c=assay.temperature_c,
            catalyst_concentration_mg_mL=assay.catalyst_concentration_value,
            buffer=assay.buffer,
            km_mM=kinetic.km_norm_value if kinetic else None,
            km_confidence=km_ev.confidence if km_ev else None,
            km_source=km_ev.source_type.value if km_ev else None,
            km_page=km_ev.page if km_ev else None,
            vmax_uM_s=kinetic.vmax_norm_value if kinetic else None,
            vmax_confidence=vmax_ev.confidence if vmax_ev else None,
            vmax_source=vmax_ev.source_type.value if vmax_ev else None,
            vmax_page=vmax_ev.page if vmax_ev else None,
            kcat_s=kinetic.kcat_s if kinetic else None,
            fit_model=kinetic.fit_model if kinetic else None,
            evidence_count=len(state.evidences),
            has_text_evidence=has_t,
            has_table_evidence=has_tbl,
            has_figure_evidence=has_fig,
            has_conflict=state.conflict_count > 0,
            overall_confidence=state.get_confidence(),
            extraction_status=state.paper.extraction_status.value,
            extraction_version=state.extraction_runs[-1].schema_version if state.extraction_runs else None,
        )










