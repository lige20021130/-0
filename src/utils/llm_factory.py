"""
LLM 客户端工厂
- 从 ModelConfigStore（运行时热切换）读取配置
- 支持 openai / anthropic / zhipu / ollama / modelscope 五种 provider
- 视觉模型单独处理（ollama_glmocr / zhipu / openai）
"""
from crewai import LLM
from loguru import logger
from typing import Optional


def _get_store():
    """延迟导入，避免循环依赖"""
    from src.api.model_manager import model_config_store
    return model_config_store


def create_llm(
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.1,
    **kwargs
) -> LLM:
    """
    工厂函数：从运行时 ModelConfigStore 读取配置，创建 LLM 实例。

    Args:
        provider: 覆盖当前 provider（None = 使用运行时配置）
        model:    覆盖当前 model（None = 使用运行时配置）
        temperature: 提取任务建议 0.0–0.2
    """
    store = _get_store()
    cfg = store.current()

    p = provider or cfg.llm_provider
    m = model or cfg.llm_model

    logger.info(f"[LLMFactory] Creating LLM: provider={p}, model={m}, temp={temperature}")

    if p == "openai":
        return LLM(
            model=m,
            api_key=cfg.openai_api_key,
            base_url=cfg.openai_base_url,
            temperature=temperature,
            **kwargs
        )
    elif p == "anthropic":
        return LLM(
            model=m,
            api_key=cfg.anthropic_api_key,
            temperature=temperature,
            **kwargs
        )
    elif p == "zhipu":
        # 智谱AI 通过 OpenAI 兼容接口
        return LLM(
            model=f"openai/{m}",
            api_key=cfg.zhipu_api_key,
            base_url="https://open.bigmodel.cn/api/paas/v4/",
            temperature=temperature,
            **kwargs
        )
    elif p == "ollama":
        return LLM(
            model=f"ollama/{m}",
            base_url=cfg.ollama_base_url,
            temperature=temperature,
            **kwargs
        )
    elif p == "openai_compatible":
        return LLM(
            model=f"openai/{m}",
            api_key=cfg.openai_compatible_api_key or "placeholder",
            base_url=cfg.openai_compatible_base_url,
            temperature=temperature,
            **kwargs
        )
    elif p == "modelscope":
        # ModelScope 使用 OpenAI 兼容接口（魔搭镜像）
        # litellm 要求 "openai/<model>" 格式来识别为 OpenAI 兼容端点
        return LLM(
            model=f"openai/{m}",
            api_key=cfg.modelscope_api_key,
            base_url=cfg.modelscope_base_url,
            temperature=temperature,
            **kwargs
        )
    else:
        raise ValueError(f"[LLMFactory] Unsupported provider: {p}")


def create_vision_llm(**kwargs) -> LLM:
    """
    创建视觉模型 LLM。
    根据 vision_model_provider 选择：
      - ollama_glmocr → 本地 GLM-OCR (Ollama)
      - zhipu         → 云端 GLM-4V
      - openai        → GPT-4o vision
    """
    store = _get_store()
    cfg = store.current()
    vp = cfg.vision_model_provider
    vm = cfg.vision_model

    logger.info(f"[LLMFactory] Creating Vision LLM: provider={vp}, model={vm}")

    if vp == "ollama_glmocr":
        return LLM(
            model=f"ollama/{vm}",
            base_url=cfg.glm_ocr_base_url if hasattr(cfg, "glm_ocr_base_url") else cfg.ollama_base_url,
            temperature=0.0,
            **kwargs
        )
    elif vp == "zhipu":
        return LLM(
            model=f"openai/{vm}",
            api_key=cfg.zhipu_api_key,
            base_url="https://open.bigmodel.cn/api/paas/v4/",
            temperature=0.0,
            **kwargs
        )
    elif vp == "openai":
        return LLM(
            model=vm,
            api_key=cfg.openai_api_key,
            base_url=cfg.openai_base_url,
            temperature=0.0,
            **kwargs
        )
    else:
        # fallback: 当做通用 ollama
        return LLM(
            model=f"ollama/{vm}",
            base_url=cfg.ollama_base_url,
            temperature=0.0,
            **kwargs
        )


def create_extraction_llm(**kwargs) -> LLM:
    """创建信息提取模型（低温度，确保准确性）"""
    return create_llm(temperature=0.0, **kwargs)


def create_reasoning_llm(**kwargs) -> LLM:
    """创建推理/验证模型"""
    return create_llm(temperature=0.1, **kwargs)


# ─── LiteLLM Gateway（可选）────────────────────────────────────
# 如需使用 LiteLLM 统一推理网关，调用 inference_router 模块：
#
#   from src.utils.inference_router import (
#       invoke, ainvoke, MODEL_ALIASES,
#       extract_fast, extract_strong, ajudge
#   )
#
# 4 个业务别名：
#   extract_fast   — 快速抽取（大批量块并行，DeepSeek/本地小模型）
#   extract_strong — 质量优先（GPT-4o / Claude Sonnet）
#   judge_strong   — 冲突裁决（最强模型）
#   local_cheap   — 本地开发调试（Qwen / GLM Ollama）
#
# 特性：自动 fallback、多 provider 统一、Langfuse tracing

