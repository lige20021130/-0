"""
视觉分析智能体 (Vision Analyst Agent)
职责：解析文献中的图表
- 电镜图（SEM/TEM）：识别形貌、估算粒径分布、识别标尺
- 动力学曲线（Lineweaver-Burk, Michaelis-Menten）：提取坐标数据点，拟合计算Km/Vmax
- 柱状图：提取相对活性数据
- 机理示意图：生成文字描述（Captioning）
"""
import json
import base64
from pathlib import Path
from typing import List, Optional
from crewai import Agent, Task, Crew
from crewai.tools import BaseTool
from pydantic import Field
from loguru import logger
import numpy as np
from scipy.optimize import curve_fit

from src.config.settings import settings
from src.models.data_models import FigureResult
from src.utils.llm_factory import create_vision_llm
from src.utils.logger import Timer
from src.utils.glm_ocr_client import GlmOcrClient


# ─── 视觉模型路由 ────────────────────────────────────────────────
# 根据 VISION_MODEL_PROVIDER 自动选择调用后端
#   ollama_glmocr → 本地 GLM-OCR (Ollama >= v0.18)
#   openai        → OpenAI GPT-4o
#   zhipu         → 智谱云端 GLM-4V

def _call_vision_model(base64_image: str, prompt: str, response_format_json: bool = True) -> str:
    """
    统一视觉模型调用函数
    根据 settings.vision_model_provider 自动路由
    """
    provider = settings.vision_model_provider.lower()

    if provider == "ollama_glmocr":
        # 本地 GLM-OCR via Ollama
        import urllib.request, urllib.error
        payload = {
            "model": settings.glm_ocr_model,
            "messages": [{
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}
                    },
                    {"type": "text", "text": prompt}
                ]
            }],
            "stream": False,
        }
        import json as _json
        data = _json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{settings.glm_ocr_base_url}/v1/chat/completions",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=settings.request_timeout) as r:
                result = _json.loads(r.read())
                return result["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            if "model failed to load" in body:
                logger.error(
                    "[VisionAnalyst] GLM-OCR 加载失败！"
                    "请将 Ollama 升级到 v0.18.0+，当前版本有 prompt 渲染 bug。"
                    "下载地址: https://github.com/ollama/ollama/releases"
                )
            raise RuntimeError(f"Ollama API error {e.code}: {body[:200]}")

    else:
        # OpenAI / 智谱兼容接口
        from openai import OpenAI
        if provider == "zhipu":
            client = OpenAI(
                api_key=settings.zhipu_api_key,
                base_url="https://open.bigmodel.cn/api/paas/v4/"
            )
            model = settings.zhipu_model
        else:
            client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url
            )
            model = settings.vision_model

        kwargs = dict(
            model=model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                ]
            }],
            temperature=0.0,
        )
        if response_format_json:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content


# ─── 工具定义 ──────────────────────────────────────────────────

class ImageEncoderTool(BaseTool):
    """将图像文件编码为base64，供视觉模型使用"""
    name: str = "encode_image"
    description: str = "将图像文件路径编码为base64格式字符串。"

    def _run(self, image_path: str) -> str:
        try:
            path = Path(image_path)
            if not path.exists():
                return json.dumps({"error": f"Image not found: {image_path}"})
            
            with open(path, "rb") as f:
                img_data = f.read()
            b64_str = base64.b64encode(img_data).decode("utf-8")
            return json.dumps({
                "base64": b64_str,
                "mime_type": "image/jpeg" if path.suffix.lower() in [".jpg", ".jpeg"] else "image/png",
                "path": str(path),
                "size_bytes": len(img_data)
            })
        except Exception as e:
            return json.dumps({"error": str(e)})


class FigureTypeClassifierTool(BaseTool):
    """使用视觉模型判断图表类型"""
    name: str = "classify_figure"
    description: str = (
        "根据图像内容判断图表类型："
        "TEM/SEM（电镜）、kinetics_curve（动力学曲线）、bar_chart（柱状图）、"
        "schematic（机理图）、other（其他）。"
    )

    def _run(self, base64_image: str, caption: str = "") -> str:
        try:
            prompt = f"""分析这张科学文献图表，判断其类型。

可选类型：
1. TEM/SEM - 透射/扫描电镜图，显示纳米颗粒形貌和标尺
2. kinetics_curve - 动力学曲线图，如Lineweaver-Burk图、Michaelis-Menten图
3. bar_chart - 柱状图，比较不同条件下的活性
4. schematic - 机理示意图，展示催化原理
5. other - 其他类型

Caption: {caption}

返回JSON：
{{"type": "TEM/SEM|kinetics_curve|bar_chart|schematic|other", "confidence": 0.95}}"""

            return _call_vision_model(base64_image, prompt)
        except Exception as e:
            return json.dumps({"error": str(e), "type": "other"})


class TEMAnalysisTool(BaseTool):
    """分析TEM/SEM电镜图"""
    name: str = "analyze_tem"
    description: str = (
        "分析TEM/SEM电镜图：识别纳米颗粒形貌、估算粒径分布、识别标尺。"
    )

    def _run(self, base64_image: str, caption: str = "") -> str:
        try:
            prompt = f"""分析这张纳米材料电镜图（TEM/SEM），提取以下信息：

1. 颗粒形貌（sphere/rod/sheet/cube/irregular）
2. 粒径范围（从标尺估算）
3. 是否有明显团聚
4. 表面修饰迹象
5. 标尺长度（如果可见）

Caption: {caption}

返回JSON：
{{
  "morphology": "...",
  "size_range_nm": "...",
  "estimated_avg_size_nm": 数字或null,
  "aggregation": "none|mild|severe",
  "surface_features": "...",
  "scale_bar_length_nm": 数字或null,
  "confidence": 0.0
}}"""
            return _call_vision_model(base64_image, prompt)
        except Exception as e:
            return json.dumps({"error": str(e)})


class KineticsCurveTool(BaseTool):
    """分析动力学曲线图，提取并拟合参数"""
    name: str = "analyze_kinetics_curve"
    description: str = (
        "分析Lineweaver-Burk或Michaelis-Menten动力学曲线，"
        "提取坐标数据点并计算Km和Vmax。"
    )

    def _run(self, base64_image: str, caption: str = "") -> str:
        try:
            prompt = f"""分析这张酶动力学曲线图（可能是Lineweaver-Burk或Michaelis-Menten），提取坐标数据。

步骤：
1. 识别坐标轴含义和单位
2. 提取5-10个关键数据点的（x, y）坐标
3. 判断曲线类型（Lineweaver-Burk: 1/S vs 1/V; Michaelis-Menten: S vs V）
4. 从曲线斜率和截距估算Km和Vmax

Caption: {caption}

返回JSON：
{{
  "curve_type": "lineweaver_burk|michaelis_menten",
  "x_axis_label": "...",
  "y_axis_label": "...",
  "data_points": [
    {{"x": 1.0, "y": 0.1}},
    ...
  ],
  "extracted_km_mM": 数字或null,
  "extracted_vmax": 数字或null,
  "method": "visual_estimation",
  "confidence": 0.0,
  "notes": "..."
}}"""
            return _call_vision_model(base64_image, prompt)
        except Exception as e:
            return json.dumps({"error": str(e)})


class BarChartTool(BaseTool):
    """分析柱状图，提取活性对比数据"""
    name: str = "analyze_bar_chart"
    description: str = "分析柱状图，提取不同条件下的相对活性数据。"

    def _run(self, base64_image: str, caption: str = "") -> str:
        try:
            prompt = f"""分析这张柱状图，提取活性对比数据。

步骤：
1. 识别x轴的条件标签
2. 识别y轴的含义（相对活性？）
3. 估算每个柱子的数值（基于y轴刻度）
4. 找出最高和最低活性

Caption: {caption}

返回JSON：
{{
  "y_axis": "...",
  "conditions": [
    {{"label": "...", "value": 数字}},
    ...
  ],
  "max_value": 数字,
  "min_value": 数字,
  "notes": "..."
}}"""
            return _call_vision_model(base64_image, prompt)
        except Exception as e:
            return json.dumps({"error": str(e)})


class SchematicCaptionTool(BaseTool):
    """生成机理图的文字描述"""
    name: str = "caption_schematic"
    description: str = "为机理示意图生成详细的文字描述，解释催化机理。"

    def _run(self, base64_image: str, caption: str = "") -> str:
        try:
            prompt = f"""详细描述这张纳米酶机理示意图。

要求：
1. 描述图中的各组成元素（纳米酶、底物、产物、反应环境）
2. 解释催化过程或机理
3. 指出关键步骤（如电子转移、活性位点、中间产物）
4. 用专业但易懂的语言

Original Caption: {caption}

返回JSON：
{{
  "schematic_summary": "整体机理概述（2-3句话）",
  "components": ["元素1", "元素2", ...],
  "process_description": "详细过程描述（3-5句话）",
  "key_insights": ["要点1", "要点2", ...]
}}"""
            return _call_vision_model(base64_image, prompt, response_format_json=False)
        except Exception as e:
            return json.dumps({"error": str(e)})


# ─── Agent 定义 ─────────────────────────────────────────────────

def create_vision_analyst_agent() -> Agent:
    return Agent(
        role="科学图表分析专家",
        goal=(
            "准确解析科学文献中的各类图表："
            "识别图表类型，从电镜图中提取形貌和粒径信息，"
            "从动力学曲线中拟合计算Km和Vmax，从柱状图中提取活性对比数据，"
            "为机理图生成详细描述。"
        ),
        backstory=(
            "你是科学图像分析专家，精通纳米材料领域的各种图表类型。"
            "能够准确识别TEM/SEM图像中的颗粒特征和标尺，"
            "擅长从动力学曲线中提取数据点并计算催化参数，"
            "能够理解复杂的机理示意图并生成清晰的文字描述。"
        ),
        tools=[
            ImageEncoderTool(),
            FigureTypeClassifierTool(),
            TEMAnalysisTool(),
            KineticsCurveTool(),
            BarChartTool(),
            SchematicCaptionTool(),
        ],
        llm=create_vision_llm(),
        verbose=True,
        max_iter=5,
    )


def create_vision_analysis_task(agent: Agent, image_path: str, caption: str = "", figure_id: str = "") -> Task:
    return Task(
        description=f"""
分析以下纳米酶文献图表：

图像路径：{image_path}
图表编号：{figure_id or "未指定"}
原始标题：{caption or "无"}

步骤：
1. 使用 encode_image 工具将图像编码
2. 使用 classify_figure 工具判断图表类型
3. 根据类型使用相应工具分析：
   - TEM/SEM → analyze_tem
   - kinetics_curve → analyze_kinetics_curve
   - bar_chart → analyze_bar_chart
   - schematic → caption_schematic

输出格式（JSON）：
{{
  "figure_id": "{figure_id}",
  "figure_type": "TEM/SEM|kinetics_curve|bar_chart|schematic|other",
  "caption": "{caption}",
  "image_path": "{image_path}",
  "extracted_data": {{
    // 根据类型不同，内容不同
    "morphology": "...",
    "size_range_nm": "...",
    "kinetics_params": {{"km_mM": ..., "vmax": ...}},
    "bar_data": [...],
    "schematic_summary": "..."
  }},
  "confidence": 0.95,
  "analysis_notes": "..."
}}
""",
        expected_output="包含图表类型和详细分析数据的JSON",
        agent=agent,
    )


# ─── 主入口函数 ──────────────────────────────────────────────────

def run_vision_analysis(image_path: str, caption: str = "", figure_id: str = "") -> dict:
    """
    运行视觉分析流程
    """
    log = logger.bind(trace_id=f"vision-{figure_id or 'unknown'}", category="agent")
    log.info(f"[VisionAnalystAgent] ▶ 开始图表分析")
    log.info(f"  图表ID: {figure_id or 'N/A'}")
    log.info(f"  图像路径: {image_path}")
    log.info(f"  标题: {caption[:80] if caption else 'N/A'}")

    agent = create_vision_analyst_agent()
    task = create_vision_analysis_task(agent, image_path, caption, figure_id)

    crew = Crew(agents=[agent], tasks=[task], verbose=True)

    with Timer(f"VisionAnalystAgent.crew_kickoff[{figure_id}]", trace_id=f"vision-{figure_id or 'unknown'}", category="agent"):
        result = crew.kickoff()

    log.info(f"[VisionAnalystAgent] ✓ 图表分析完成: {figure_id}")

    try:
        raw = result.raw if hasattr(result, "raw") else str(result)
        if raw.strip().startswith("```"):
            raw = raw.strip().split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        log.info(f"  图表类型: {parsed.get('figure_type', 'unknown')}")
        log.info(f"  置信度: {parsed.get('confidence', 'N/A')}")
        return parsed
    except Exception as e:
        log.error(f"[VisionAnalystAgent] ✗ 结果解析失败: {e}")
        return {"error": str(e), "raw": str(result)}
