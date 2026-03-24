"""
文本挖掘智能体 (Text Mining Agent)
职责：从文献文本中提取纳米酶核心实体和参数
- 材料信息：类型、尺寸、形貌、表面修饰
- 合成方法：方法、前驱体、温度、时间
- 催化性能：底物、Km、Vmax、酶类型、pH、温度
- 应用场景：领域、检测目标、检测限
"""
import json
from crewai import Agent, Task, Crew
from crewai.tools import BaseTool
from pydantic import Field
from loguru import logger

from src.config.settings import settings
from src.models.data_models import (
    NanozymeInfo, SynthesisInfo, KineticParams, ApplicationInfo
)
from src.utils.llm_factory import create_extraction_llm
from src.utils.logger import Timer
from src.utils.structured_llm import complete_structured_json


# ─── API 客户端辅助函数 ──────────────────────────────────────────

def _make_openai_client():
    """从 ModelConfigStore 读取当前激活配置，返回 OpenAI 兼容客户端"""
    from openai import OpenAI
    from src.api.model_manager import model_config_store
    cfg = model_config_store.current()
    p = cfg.llm_provider

    if p == "modelscope":
        return OpenAI(
            api_key=cfg.modelscope_api_key,
            base_url=cfg.modelscope_base_url,
        ), cfg.llm_model
    elif p == "zhipu":
        return OpenAI(
            api_key=cfg.zhipu_api_key,
            base_url=cfg.zhipu_base_url or "https://open.bigmodel.cn/api/paas/v4/",
        ), cfg.llm_model
    elif p == "openai":
        return OpenAI(
            api_key=cfg.openai_api_key,
            base_url=cfg.openai_base_url,
        ), cfg.llm_model
    elif p == "anthropic":
        # anthropic 不支持 openai SDK，回退到 openai 兼容层
        return OpenAI(
            api_key=cfg.anthropic_api_key,
            base_url="https://api.anthropic.com/v1",
        ), cfg.llm_model
    else:
        # 默认：尝试用 openai 配置
        return OpenAI(
            api_key=cfg.openai_api_key or "sk-placeholder",
            base_url=cfg.openai_base_url or "https://api.openai.com/v1",
        ), cfg.llm_model


# ─── 工具定义 ──────────────────────────────────────────────────

class NanozymeExtractTool(BaseTool):
    """提取纳米酶材料信息"""
    name: str = "extract_nanozyme_info"
    description: str = (
        "从纳米酶文献文本中提取材料相关实体："
        "纳米酶类型（Fe3O4/CeO2/AuNPs等）、化学组成、粒径（nm）、形貌、表面修饰。"
        "使用Few-Shot Prompting提高准确性。"
    )

    def _run(self, text: str) -> str:
        prompt = f"""你是纳米酶领域的专家。从以下科学文献文本中提取纳米酶材料信息，以JSON格式返回：

Few-shot Examples:

Example 1:
Input: "Fe3O4 nanoparticles with average size of 12 nm and spherical morphology were synthesized..."
Output: {{
  "nanozyme_type": "Fe3O4",
  "composition": "Fe3O4",
  "size_nm": 12.0,
  "size_range": null,
  "morphology": "sphere",
  "surface_modification": null,
  "crystal_structure": null
}}

Example 2:
Input: "CeO2 nanorods with lengths of 50-100 nm were modified with citric acid..."
Output: {{
  "nanozyme_type": "CeO2",
  "composition": "CeO2",
  "size_nm": null,
  "size_range": "50-100 nm",
  "morphology": "rod",
  "surface_modification": "citric acid",
  "crystal_structure": null
}}

Now extract from:
{text[:4000]}

Return JSON only, no markdown blocks:
{{
  "nanozyme_type": "... or null",
  "composition": "... or null",
  "size_nm": 数字或null,
  "size_range": "...或null",
  "morphology": "...或null",
  "surface_modification": "...或null",
  "crystal_structure": "...或null"
}}"""

        try:
            payload = complete_structured_json(prompt, expected="object", temperature=0.0)
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Nanozyme extract failed: {e}")
            return json.dumps({"error": str(e)})


class SynthesisExtractTool(BaseTool):
    """提取合成方法信息"""
    name: str = "extract_synthesis"
    description: str = (
        "提取纳米酶合成方法：方法名称（水热/共沉淀/溶胶凝胶）、"
        "前驱体列表、反应温度（℃）、反应时间（小时）、溶剂。"
    )

    def _run(self, text: str) -> str:
        prompt = f"""提取纳米酶合成方法信息，以JSON返回：

Example:
Input: "The nanozyme was synthesized via hydrothermal method at 180°C for 12 h using FeCl3·6H2O and NaBH4 in water."
Output: {{
  "method": "hydrothermal method",
  "precursors": ["FeCl3·6H2O", "NaBH4"],
  "temperature_celsius": 180,
  "reaction_time_h": 12,
  "solvent": "water",
  "additional_conditions": null
}}

Text to extract:
{text[:3000]}

Return JSON only:
{{
  "method": "...或null",
  "precursors": ["..."]或[],
  "temperature_celsius": 数字或null,
  "reaction_time_h": 数字或null,
  "solvent": "...或null",
  "additional_conditions": "...或null"
}}"""

        try:
            payload = complete_structured_json(prompt, expected="object", temperature=0.0)
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})


class KineticsExtractTool(BaseTool):
    """提取催化动力学参数"""
    name: str = "extract_kinetics"
    description: str = (
        "提取纳米酶催化动力学参数：底物（H2O2/TMB等）、"
        "Km值（mM）、Vmax、最适pH、最适温度、酶模拟类型（POD/CAT/SOD/OXD）。"
    )

    def _run(self, text: str) -> str:
        prompt = f"""提取纳米酶催化动力学参数，可能有多组数据，以JSON数组返回：

Example 1:
Input: "The Fe3O4 nanozyme showed peroxidase-like activity with Km of 0.2 mM for TMB and Vmax of 15.6 μM/s at pH 4.0"
Output: [
  {{
    "substrate": "TMB",
    "km_mM": 0.2,
    "vmax_uM_s": 15.6,
    "kcat_s": null,
    "optimal_ph": 4.0,
    "optimal_temp_celsius": null,
    "enzyme_mimicking": "POD"
  }}
]

Example 2:
Input: "The nanozyme exhibited both POD activity (Km=0.5mM, Vmax=20.1) and CAT activity (Km=15mM)"
Output: [
  {{
    "substrate": null,
    "km_mM": 0.5,
    "vmax_uM_s": 20.1,
    "enzyme_mimicking": "POD"
  }},
  {{
    "substrate": null,
    "km_mM": 15,
    "vmax_uM_s": null,
    "enzyme_mimicking": "CAT"
  }}
]

Text to extract:
{text[:5000]}

Return JSON array only:
[
  {{
    "substrate": "...或null",
    "km_mM": 数字或null,
    "vmax_uM_s": 数字或null,
    "kcat_s": 数字或null,
    "optimal_ph": 数字或null,
    "optimal_temp_celsius": 数字或null,
    "enzyme_mimicking": "POD|CAT|SOD|OXD|HRP|null"
  }}
]"""

        try:
            payload = complete_structured_json(prompt, expected="array", temperature=0.0)
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})


class ApplicationExtractTool(BaseTool):
    """提取应用信息"""
    name: str = "extract_application"
    description: str = (
        "提取纳米酶应用场景：应用领域（biosensor/therapy/imaging/antibacterial）、"
        "检测目标、检测限（nM）、线性范围、样品基质。"
    )

    def _run(self, text: str) -> str:
        prompt = f"""提取纳米酶应用信息，以JSON返回：

Example:
Input: "The nanozyme-based biosensor could detect H2O2 with LOD of 50 nM in the range of 0.1-10 μM. Human serum samples were tested."
Output: {{
  "application_field": "biosensor",
  "detection_target": "H2O2",
  "lod_nM": 50,
  "linear_range": "0.1-10 μM",
  "sample_matrix": "human serum",
  "in_vivo_vitro": "vitro"
}}

Text to extract:
{text[:3000]}

Return JSON only:
{{
  "application_field": "biosensor|therapy|imaging|antibacterial|null",
  "detection_target": "...或null",
  "lod_nM": 数字或null,
  "linear_range": "...或null",
  "sample_matrix": "...或null",
  "in_vivo_vitro": "in_vivo|vitro|null"
}}"""

        try:
            payload = complete_structured_json(prompt, expected="object", temperature=0.0)
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})


# ─── Agent 定义 ─────────────────────────────────────────────────

def create_text_mining_agent() -> Agent:
    return Agent(
        role="纳米酶信息提取专家",
        goal=(
            "从科学文献文本中精准提取纳米酶相关的结构化信息："
            "材料属性、合成方法、催化动力学参数、应用场景等。"
        ),
        backstory=(
            "你是纳米酶领域的信息挖掘专家，熟悉该领域的专业术语和表达习惯。"
            "能够准确识别并提取文献中的关键数据，"
            "如Fe3O4、CeO2等纳米酶类型，POD、CAT等酶模拟活性，"
            "以及Km、Vmax等动力学参数。"
        ),
        tools=[
            NanozymeExtractTool(),
            SynthesisExtractTool(),
            KineticsExtractTool(),
            ApplicationExtractTool(),
        ],
        llm=create_extraction_llm(),
        verbose=True,
        max_iter=5,
    )


def create_text_mining_task(agent: Agent, sections: dict, abstract: str = "") -> Task:
    full_text = "\n".join([f"{k}: {v[:1000]}" for k, v in sections.items()])
    if abstract:
        full_text = f"Abstract: {abstract}\n\n{full_text}"

    return Task(
        description=f"""
从以下纳米酶文献文本中提取所有关键信息：

文献内容：
{full_text}

提取要求：
1. 使用 extract_nanozyme_info 提取纳米酶材料信息
2. 使用 extract_synthesis 提取合成方法
3. 使用 extract_kinetics 提取动力学参数（可能有多组）
4. 使用 extract_application 提取应用场景

输出格式（JSON）：
{{
  "nanozyme": {{
    "nanozyme_type": "...",
    "composition": "...",
    "size_nm": ...,
    "morphology": "..."
  }},
  "synthesis": {{
    "method": "...",
    "precursors": ["..."],
    "temperature_celsius": ...
  }},
  "kinetics": [
    {{
      "substrate": "...",
      "km_mM": ...,
      "enzyme_mimicking": "POD"
    }}
  ],
  "application": {{
    "application_field": "...",
    "detection_target": "...",
    "lod_nM": ...
  }},
  "extraction_confidence": 0.9,
  "extraction_notes": "备注信息"
}}
""",
        expected_output="包含材料、合成、动力学、应用信息的完整JSON",
        agent=agent,
    )


# ─── 主入口函数 ──────────────────────────────────────────────────

def run_text_mining(sections: dict, abstract: str = "") -> dict:
    """
    运行文本挖掘流程
    """
    log = logger.bind(trace_id="text-mining", category="agent")
    log.info("[TextMiningAgent] ▶ 开始文本挖掘")
    log.info(f"  输入章节数: {len(sections)}")
    log.info(f"  摘要长度: {len(abstract)} 字符")

    full_text = "\n".join([f"{k}: {v[:1500]}" for k, v in sections.items()])
    if abstract:
        full_text = f"Abstract: {abstract}\n\n{full_text}"

    with Timer("TextMiningAgent.direct_extract", trace_id="text-mining", category="agent"):
        nanozyme_raw = NanozymeExtractTool()._run(full_text)
        synthesis_raw = SynthesisExtractTool()._run(full_text)
        kinetics_raw = KineticsExtractTool()._run(full_text)
        application_raw = ApplicationExtractTool()._run(full_text)

    try:
        nanozyme = json.loads(nanozyme_raw)
        synthesis = json.loads(synthesis_raw)
        kinetics = json.loads(kinetics_raw)
        application = json.loads(application_raw)
    except Exception as e:
        log.error(f"[TextMiningAgent] ✗ 结构化结果解析失败: {e}")
        return {
            "error": str(e),
            "raw": {
                "nanozyme": nanozyme_raw,
                "synthesis": synthesis_raw,
                "kinetics": kinetics_raw,
                "application": application_raw,
            },
        }

    errors = [
        value["error"]
        for value in (nanozyme, synthesis, application)
        if isinstance(value, dict) and "error" in value
    ]
    if isinstance(kinetics, dict) and "error" in kinetics:
        errors.append(kinetics["error"])
        kinetics = []

    parsed = {
        "nanozyme": nanozyme if isinstance(nanozyme, dict) and "error" not in nanozyme else {},
        "synthesis": synthesis if isinstance(synthesis, dict) and "error" not in synthesis else {},
        "kinetics": kinetics if isinstance(kinetics, list) else [],
        "application": application if isinstance(application, dict) and "error" not in application else {},
        "extraction_confidence": 0.9 if not errors else 0.6,
        "extraction_notes": "; ".join(errors) if errors else "direct_structured_extraction",
    }

    log.info("[TextMiningAgent] ✓ 文本挖掘完成")
    log.info(f"  纳米酶类型: {parsed.get('nanozyme', {}).get('nanozyme_type', 'N/A')}")
    log.info(f"  动力学组数: {len(parsed.get('kinetics', []))}")
    log.info(f"  应用领域: {parsed.get('application', {}).get('application_field', 'N/A')}")
    return parsed
