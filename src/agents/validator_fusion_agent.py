"""
校验融合智能体 (Validator & Fusion Agent)
职责：
1. 对比文本提取结果与图表解析结果
2. 识别数据冲突（如文本Km=0.5mM，图表拟合=5.0mM）
3. 融合多方数据，生成最终标准化结果
4. 标记冲突项供人工复核
"""
import json
from typing import List, Dict, Any, Optional
from crewai import Agent, Task, Crew
from crewai.tools import BaseTool
from pydantic import Field
from loguru import logger

from src.config.settings import settings
from src.models.data_models import (
    KineticParams, ConflictStatus, AgentStatus
)
from src.utils.llm_factory import create_reasoning_llm
from src.utils.logger import Timer


# ─── 工具定义 ──────────────────────────────────────────────────

class DataConflictDetectorTool(BaseTool):
    """检测文本与视觉数据的冲突"""
    name: str = "detect_conflicts"
    description: str = (
        "对比文本提取的动力学参数与图表解析结果，"
        "识别数值冲突（如Km值差异>30%）并标记。"
    )

    def _run(self, text_data: dict, vision_data: dict) -> str:
        try:
            from openai import OpenAI
            client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url
            )
            
            prompt = f"""对比以下两组数据，检测冲突。

文本提取数据（Text Mining）：
{json.dumps(text_data.get("kinetics", []), indent=2, ensure_ascii=False)}

图表解析数据（Vision Analyst）：
{json.dumps(vision_data.get("extracted_data", {}), indent=2, ensure_ascii=False)}

检测规则：
1. 对于动力学参数（Km, Vmax），如果两组数据都存在且差异>30%，标记为冲突
2. 对于其他参数（形貌、粒径），如果描述矛盾，标记为冲突
3. 对于文本中没有但图表有的参数，标记为"仅图表"
4. 对于图表没有但文本有的参数，标记为"仅文本"

返回JSON数组，每个元素代表一个参数的检测结果：
{{
  "parameter": "Km_mM|Vmax|morphology|...",
  "text_value": "值或null",
  "vision_value": "值或null",
  "status": "ok|conflict|text_only|vision_only",
  "confidence_text": 0.9,
  "confidence_vision": 0.85,
  "recommended_value": "推荐值或null",
  "conflict_reason": "冲突原因说明或null",
  "needs_human_review": true/false
}}"""

            resp = client.chat.completions.create(
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                response_format={"type": "json_object"}
            )
            return resp.choices[0].message.content
        except Exception as e:
            return json.dumps({"error": str(e)})


class DataFusionTool(BaseTool):
    """融合数据生成最终标准化结果"""
    name: str = "fuse_data"
    description: str = (
        "根据冲突检测结果，融合文本和视觉数据，"
        "生成最终标准化JSON，标注置信度和冲突状态。"
    )

    def _run(self, text_data: dict, vision_data: dict, conflicts: dict) -> str:
        try:
            from openai import OpenAI
            client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url
            )
            
            prompt = f"""融合以下数据，生成最终标准化结果。

文本数据：
{json.dumps(text_data, indent=2, ensure_ascii=False)}

视觉数据：
{json.dumps(vision_data, indent=2, ensure_ascii=False)}

冲突检测结果：
{json.dumps(conflicts, indent=2, ensure_ascii=False)}

融合规则：
1. 对于无冲突的数据：使用两者中置信度更高的，或文本数据（通常更准确）
2. 对于冲突数据：在 recommended_value 中使用置信度更高的，并设置 conflict_status="conflict"
3. 对于仅文本或仅视觉的数据：直接使用，标记为仅来源
4. 计算整体置信度（综合各项参数）

返回JSON：
{{
  "nanozyme": {{
    "nanozyme_type": "...",
    "morphology": "...",
    "size_nm": ...,
    "conflict_status": "ok",
    "source": "text|vision|both"
  }},
  "synthesis": {{...}},
  "kinetics": [
    {{
      "substrate": "...",
      "km_mM": ...,
      "vmax_uM_s": ...,
      "optimal_ph": ...,
      "enzyme_mimicking": "POD",
      "source": "text",
      "conflict_status": "ok",
      "confidence": 0.9,
      "conflict_note": null
    }}
  ],
  "application": {{...}},
  "figures_summary": {{
    "total_figures": ...,
    "tem_count": ...,
    "kinetics_count": ...,
    "bar_chart_count": ...,
    "schematic_count": ...
  }},
  "overall_confidence": 0.88,
  "conflict_count": 0,
  "fusion_notes": "..."
}}"""

            resp = client.chat.completions.create(
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                response_format={"type": "json_object"}
            )
            return resp.choices[0].message.content
        except Exception as e:
            return json.dumps({"error": str(e)})


# ─── Agent 定义 ─────────────────────────────────────────────────

def create_validator_fusion_agent() -> Agent:
    return Agent(
        role="数据校验与融合专家",
        goal=(
            "对比文本挖掘和视觉分析的结果，"
            "检测数据冲突，融合生成最终的高置信度结构化数据。"
        ),
        backstory=(
            "你是数据质量控制的专家，擅长多源数据的交叉验证和融合。"
            "能够敏锐发现文本提取与图表解析之间的矛盾，"
            "根据置信度和可靠性做出合理判断，"
            "为最终数据集提供质量保证。"
        ),
        tools=[DataConflictDetectorTool(), DataFusionTool()],
        llm=create_reasoning_llm(),
        verbose=True,
        max_iter=5,
    )


def create_validation_task(agent: Agent, text_data: dict, vision_data: dict) -> Task:
    return Task(
        description=f"""
校验并融合以下两组数据：

【文本挖掘结果】
{json.dumps(text_data, indent=2, ensure_ascii=False)}

【视觉分析结果】
{json.dumps(vision_data, indent=2, ensure_ascii=False)}

步骤：
1. 使用 detect_conflicts 工具检测冲突
2. 使用 fuse_data 工具融合生成最终结果
3. 统计冲突数量和整体置信度

输出格式（JSON）：
{{
  "fused_data": {{
    "nanozyme": {{...}},
    "synthesis": {{...}},
    "kinetics": [...],
    "application": {{...}},
    "figures_summary": {{...}}
  }},
  "conflicts_report": [
    {{
      "parameter": "...",
      "text_value": "...",
      "vision_value": "...",
      "conflict_reason": "...",
      "needs_human_review": true
    }}
  ],
  "overall_confidence": 0.0,
  "conflict_count": 0,
  "validation_passed": true/false,
  "fusion_notes": "..."
}}
""",
        expected_output="包含融合数据、冲突报告和验证结果的JSON",
        agent=agent,
    )


# ─── 主入口函数 ──────────────────────────────────────────────────

def run_validator_fusion(text_data: dict, vision_data: dict) -> dict:
    """
    运行校验融合流程
    """
    log = logger.bind(trace_id="validator", category="agent")
    log.info("[ValidatorFusionAgent] ▶ 开始校验与融合")
    log.info(f"  文本数据键: {list(text_data.keys())}")
    log.info(f"  视觉数据图表数: {vision_data.get('total_figures', 0)}")

    agent = create_validator_fusion_agent()
    task = create_validation_task(agent, text_data, vision_data)

    crew = Crew(agents=[agent], tasks=[task], verbose=True)

    with Timer("ValidatorFusionAgent.crew_kickoff", trace_id="validator", category="agent"):
        result = crew.kickoff()

    log.info("[ValidatorFusionAgent] ✓ 校验融合完成")

    try:
        raw = result.raw if hasattr(result, "raw") else str(result)
        if raw.strip().startswith("```"):
            raw = raw.strip().split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        conflicts = parsed.get("conflicts_report", [])
        log.info(f"  冲突数: {parsed.get('conflict_count', 0)}")
        log.info(f"  置信度: {parsed.get('overall_confidence', 'N/A')}")
        if conflicts:
            for c in conflicts:
                log.warning(f"    ⚠ 冲突: {c.get('parameter')} — {c.get('conflict_reason', '')}")
        return parsed
    except Exception as e:
        log.error(f"[ValidatorFusionAgent] ✗ 结果解析失败: {e}")
        return {"error": str(e), "raw": str(result)}


# ─── 辅助函数 ──────────────────────────────────────────────────

def calculate_confidence(text_conf: float, vision_conf: float, source: str) -> float:
    """计算融合后的置信度"""
    if source == "both":
        return (text_conf + vision_conf) / 2
    elif source == "text":
        return text_conf * 0.9  # 文本数据稍降权
    elif source == "vision":
        return vision_conf * 0.8  # 视觉数据降权更多
    return 0.0


def format_conflict_for_review(conflict: dict) -> str:
    """格式化冲突信息供人工复核"""
    return (
        f"参数: {conflict.get('parameter', 'unknown')}\n"
        f"文本值: {conflict.get('text_value', 'N/A')}\n"
        f"视觉值: {conflict.get('vision_value', 'N/A')}\n"
        f"冲突原因: {conflict.get('conflict_reason', 'unknown')}\n"
    )
