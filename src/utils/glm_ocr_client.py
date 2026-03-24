"""
GLM-OCR 本地调用客户端
支持通过 Ollama 调用本地部署的 GLM-OCR 模型
模型存储路径：D:/work buddy/nanozyme-agent/ocr/
Ollama 版本要求：>= v0.18.0 （v0.17.5 有 GLM-OCR prompt 渲染 bug）
"""
import base64
import json
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional
from loguru import logger


class GlmOcrClient:
    """
    GLM-OCR 本地推理客户端
    
    通过 Ollama OpenAI 兼容接口调用本地 glm-ocr 模型
    """

    def __init__(
        self,
        model: str = "glm-ocr",
        base_url: str = "http://localhost:11434",
        timeout: int = 120,
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._check_availability()

    def _check_availability(self) -> bool:
        """检查 Ollama 服务和 glm-ocr 模型是否可用"""
        try:
            req = urllib.request.Request(f"{self.base_url}/api/tags")
            with urllib.request.urlopen(req, timeout=5) as r:
                data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            if any(self.model in m for m in models):
                logger.info(f"[GlmOcrClient] ✓ {self.model} 已就绪 (Ollama: {self.base_url})")
                return True
            else:
                available = ", ".join(models) if models else "无"
                logger.warning(
                    f"[GlmOcrClient] ⚠ {self.model} 不在模型列表中。"
                    f"可用模型: {available}"
                )
                return False
        except Exception as e:
            logger.warning(f"[GlmOcrClient] ⚠ Ollama 服务不可达: {e}")
            return False

    def encode_image(self, image_path: str) -> str:
        """将图像文件编码为 base64"""
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")

    def analyze_figure(
        self,
        image_path: str,
        caption: str = "",
        figure_type_hint: str = "",
        task: str = "general_ocr",
    ) -> dict:
        """
        分析科学文献图表
        
        Args:
            image_path: 图像文件路径
            caption: 图表标题（来自文献）
            figure_type_hint: 图表类型提示 (TEM/SEM, kinetics_curve, bar_chart, schematic)
            task: 任务类型 (general_ocr, kinetics_extract, morphology_analysis)
        
        Returns:
            分析结果 dict
        """
        logger.info(f"[GlmOcrClient] 分析图表: {Path(image_path).name}")

        # 根据任务类型构建 prompt
        prompt = self._build_prompt(caption, figure_type_hint, task)

        # 编码图像
        img_b64 = self.encode_image(image_path)

        # 构建 Ollama API 请求（OpenAI 兼容格式）
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{img_b64}"
                            }
                        },
                        {
                            "type": "text",
                            "text": prompt
                        }
                    ]
                }
            ],
            "stream": False,
        }

        url = f"{self.base_url}/v1/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                result = json.loads(resp.read())
                content = result["choices"][0]["message"]["content"]
                logger.debug(f"[GlmOcrClient] Raw response: {content[:200]}")
                return self._parse_response(content, task)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            logger.error(f"[GlmOcrClient] HTTP {e.code}: {body[:300]}")
            # 如果是 500 且提示模型加载失败，给出明确提示
            if e.code == 500 and "model failed to load" in body:
                logger.error(
                    "[GlmOcrClient] ✗ 模型加载失败！"
                    "可能原因：Ollama 版本过低（需要 >= v0.18.0）"
                    "请升级 Ollama: https://ollama.com/download"
                )
            return {"error": f"HTTP {e.code}: {body[:200]}", "raw": ""}
        except Exception as e:
            logger.error(f"[GlmOcrClient] 请求失败: {e}")
            return {"error": str(e), "raw": ""}

    def _build_prompt(self, caption: str, figure_type_hint: str, task: str) -> str:
        """根据任务类型构建分析 prompt"""
        base_context = f"图表标题: {caption}\n" if caption else ""
        type_hint = f"图表类型提示: {figure_type_hint}\n" if figure_type_hint else ""

        if task == "kinetics_extract":
            return f"""{base_context}{type_hint}
这是一张纳米酶动力学实验的图表。请仔细分析并提取以下信息：

1. **图表类型**：Lineweaver-Burk图（1/v vs 1/[S]）、Michaelis-Menten图（v vs [S]）、还是其他？
2. **坐标轴信息**：X轴标签、Y轴标签、单位
3. **数值提取**：
   - 如果是Lineweaver-Burk图：Y截距（1/Vmax）、X截距（-1/Km）、斜率（Km/Vmax）
   - 如果是Michaelis-Menten图：饱和速率Vmax、半饱和浓度Km
4. **数据点**：列出可见的关键数据点坐标
5. **计算结果**：Km（μM或mM）、Vmax（μM/min或nM/s）、kcat（如可计算）

以JSON格式输出：
{{
  "figure_type": "lineweaver_burk|michaelis_menten|other",
  "x_axis": {{"label": "", "unit": ""}},
  "y_axis": {{"label": "", "unit": ""}},
  "km": {{"value": null, "unit": ""}},
  "vmax": {{"value": null, "unit": ""}},
  "data_points": [],
  "confidence": 0.0,
  "notes": ""
}}"""

        elif task == "morphology_analysis":
            return f"""{base_context}{type_hint}
这是一张纳米酶的电镜图（TEM或SEM）。请分析：

1. **成像类型**：TEM（透射电镜）还是SEM（扫描电镜）？
2. **形貌描述**：颗粒形状（球形、立方体、棒状、花状等）
3. **粒径估计**：根据标尺估算粒径范围（nm）
4. **标尺信息**：图中标注的标尺值（如"20 nm"）
5. **分散性**：颗粒是否均匀分散，有无团聚

以JSON格式输出：
{{
  "figure_type": "TEM|SEM",
  "morphology": "",
  "particle_size_range": {{"min": null, "max": null, "unit": "nm"}},
  "scale_bar": {{"value": null, "unit": "nm"}},
  "dispersity": "good|moderate|poor",
  "confidence": 0.0,
  "notes": ""
}}"""

        else:  # general_ocr
            return f"""{base_context}{type_hint}
请对这张科学文献图表进行全面分析，提取所有可见的文字、数字和数据信息。

输出内容：
1. 图表类型（电镜图/动力学曲线/柱状图/示意图/其他）
2. 图表中的所有文字和数字
3. 坐标轴信息（如果有）
4. 关键数值和结论

以JSON格式输出：
{{
  "figure_type": "",
  "extracted_text": [],
  "axis_info": {{}},
  "key_values": {{}},
  "description": "",
  "confidence": 0.0
}}"""

    def _parse_response(self, content: str, task: str) -> dict:
        """解析模型返回内容"""
        # 提取 JSON 块
        raw = content.strip()

        # 去掉 markdown 代码块
        if "```json" in raw:
            start = raw.find("```json") + 7
            end = raw.find("```", start)
            raw = raw[start:end].strip()
        elif "```" in raw:
            parts = raw.split("```")
            if len(parts) >= 3:
                raw = parts[1].strip()

        try:
            result = json.loads(raw)
            result["raw_response"] = content
            return result
        except json.JSONDecodeError:
            # 返回原始文本
            logger.warning("[GlmOcrClient] 无法解析为JSON，返回原始文本")
            return {
                "raw_response": content,
                "description": content,
                "confidence": 0.3,
                "parse_error": True,
            }


def create_glm_ocr_client(
    model: str = "glm-ocr",
    base_url: str = "http://localhost:11434",
) -> GlmOcrClient:
    """创建 GLM-OCR 客户端实例"""
    return GlmOcrClient(model=model, base_url=base_url)


# ── 便捷函数 ──────────────────────────────────────────────────────────────────

def analyze_figure_local(
    image_path: str,
    caption: str = "",
    task: str = "general_ocr",
    base_url: str = "http://localhost:11434",
) -> dict:
    """
    本地 GLM-OCR 图表分析的便捷函数
    
    Usage:
        result = analyze_figure_local("figure1.png", caption="Fig. 1 Kinetics")
    """
    client = GlmOcrClient(base_url=base_url)
    return client.analyze_figure(image_path, caption=caption, task=task)
