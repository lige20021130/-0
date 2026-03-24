"""
LiteLLM 统一推理网关

设计原则：
- 所有模型调用走 LiteLLM，业务代码永远不直接碰厂商模型名
- 只暴露四个业务别名：extract_fast / extract_strong / judge_strong / local_cheap
- 支持模型能力标签（supports_vision, supports_json_schema, latency_tier...）
- 自动回调 Langfuse 做 tracing
"""

from __future__ import annotations

import os
import time
from typing import Any, Literal, Optional, Union
from dataclasses import dataclass, field

from loguru import logger

from src.api.model_manager import model_config_store


# ─── 业务别名 → LiteLLM model string 映射 ────────────────────

MODEL_ALIASES: dict[str, dict[str, Any]] = {
    "extract_fast": {
        "description": "快速抽取，适合大批量文本块（优先本地图谱/DeepSeek）",
        "primary": "openai/gpt-4o-mini",
        "fallbacks": ["deepseek/deepseek-chat", "anthropic/claude-3-haiku"],
        "supports_vision": False,
        "supports_json_schema": True,
        "latency_tier": "fast",
        "cost_tier": "low",
    },
    "extract_strong": {
        "description": "质量优先抽取，适合正文关键段落（GPT-4o / Claude Sonnet）",
        "primary": "openai/gpt-4o",
        "fallbacks": ["anthropic/claude-3-5-sonnet", "gemini/gemini-1.5-pro"],
        "supports_vision": False,
        "supports_json_schema": True,
        "latency_tier": "medium",
        "cost_tier": "high",
    },
    "judge_strong": {
        "description": "冲突裁决节点（Claude Sonnet / GPT-4o）",
        "primary": "anthropic/claude-3-5-sonnet-20240620",
        "fallbacks": ["openai/gpt-4o"],
        "supports_vision": False,
        "supports_json_schema": True,
        "latency_tier": "slow",
        "cost_tier": "high",
    },
    "local_cheap": {
        "description": "本地小模型，适合开发调试（Qwen / GLM 本地部署）",
        "primary": "ollama/qwen3.5:2b",
        "fallbacks": ["ollama/qwen2.5:3b"],
        "supports_vision": False,
        "supports_json_schema": False,
        "latency_tier": "fast",
        "cost_tier": "free",
        "local": True,
    },
}


@dataclass
class LLMCallResult:
    """LLM 调用结果（含元数据，用于 tracing）"""
    content: str
    model: str
    provider: str
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    error: Optional[str] = None
    trace_id: Optional[str] = None
    prompt_version: Optional[str] = None


@dataclass
class LLMCallOptions:
    """LLM 调用选项"""
    model_alias: str = "extract_strong"
    temperature: float = 0.0
    max_tokens: int = 4096
    json_mode: bool = True
    response_schema: Optional[dict] = None
    timeout: int = 120
    extra: dict[str, Any] = field(default_factory=dict)


def _resolve_model_string(alias: str) -> tuple[str, dict[str, str]]:
    """将业务别名解析为实际 LiteLLM model string 和 provider 配置"""
    alias_config = MODEL_ALIASES.get(alias, MODEL_ALIASES["extract_strong"])
    primary = alias_config["primary"]

    runtime_cfg = model_config_store.current()

    if runtime_cfg.llm_provider == "openai":
        model_string = f"openai/{runtime_cfg.openai_model or 'gpt-4o'}"
        kwargs = {
            "api_key": runtime_cfg.openai_api_key,
            "base_url": runtime_cfg.openai_base_url or None,
        }
    elif runtime_cfg.llm_provider == "anthropic":
        model_string = f"anthropic/{runtime_cfg.anthropic_model or 'claude-3-5-sonnet-20240620'}"
        kwargs = {"api_key": runtime_cfg.anthropic_api_key}
    elif runtime_cfg.llm_provider == "zhipu":
        model_string = f"openai/{runtime_cfg.zhipu_model or 'glm-4'}"
        kwargs = {
            "api_key": runtime_cfg.zhipu_api_key,
            "base_url": "https://open.bigmodel.cn/api/paas/v4/",
        }
    elif runtime_cfg.llm_provider == "ollama":
        model_string = f"ollama/{runtime_cfg.ollama_model or 'qwen3.5:2b'}"
        kwargs = {
            "api_key": "ollama",
            "base_url": f"{runtime_cfg.ollama_base_url}/v1",
        }
    elif runtime_cfg.llm_provider == "openai_compatible":
        model_string = f"openai/{runtime_cfg.openai_compatible_model or runtime_cfg.llm_model or 'local-model'}"
        kwargs = {
            "api_key": runtime_cfg.openai_compatible_api_key or "placeholder",
            "base_url": runtime_cfg.openai_compatible_base_url,
        }
    elif runtime_cfg.llm_provider == "modelscope":
        # ModelScope 使用 OpenAI-compatible API，端点为 /v1/chat/completions
        # 注意：LiteLLM 默认把 model 名发到 base_url，我们只传模型名本身（不带 openai/ 前缀）
        # base_url 末尾不能有 /chat/completions，否则路径会重复
        base_url = (runtime_cfg.modelscope_base_url or "https://api-inference.modelscope.cn/v1").rstrip("/")
        model_string = runtime_cfg.modelscope_model or "ZhipuAI/GLM-5"
        kwargs = {
            "api_key": runtime_cfg.modelscope_api_key,
            "base_url": base_url,
            "api_version": "2024-07-01",
        }
    else:
        parts = primary.split("/", 1)
        model_string = primary
        kwargs = {}

    return model_string, kwargs


_litellm_module = None

def _get_litellm():
    global _litellm_module
    if _litellm_module is None:
        try:
            import litellm
            litellm.drop_params = True
            litellm.set_verbose = False
            litellm.add_function_to_prompt = False
            _litellm_module = litellm
        except ImportError:
            logger.warning("LiteLLM 未安装")
            return None
    return _litellm_module


async def ainvoke(
    messages: list[dict],
    options: Optional[LLMCallOptions] = None,
) -> LLMCallResult:
    """异步调用 LLM（主入口）"""
    options = options or LLMCallOptions()
    litellm = _get_litellm()

    if litellm is None:
        return LLMCallResult(
            content="", model="unknown", provider="unknown",
            latency_ms=0, error="LiteLLM 未安装"
        )

    model_string, provider_kwargs = _resolve_model_string(options.model_alias)

    litellm_kwargs: dict[str, Any] = {
        "model": model_string,
        "messages": messages,
        "temperature": options.temperature,
        "max_tokens": options.max_tokens,
        "timeout": options.timeout,
        **provider_kwargs,
        **options.extra,
    }

    if options.json_mode and options.response_schema:
        litellm_kwargs["response_format"] = {"type": "json_object", "json_schema": options.response_schema}
    elif options.json_mode:
        litellm_kwargs["response_format"] = {"type": "json_object"}

    start = time.time()
    error_msg = None
    content = ""

    try:
        response = await litellm.acompletion(**litellm_kwargs)
        if hasattr(response, "choices") and response.choices:
            message = response.choices[0].message
            content = message.content or ""

        usage = getattr(response, "usage", None)
        tokens_in = getattr(usage, "prompt_tokens", 0) if usage else 0
        tokens_out = getattr(usage, "completion_tokens", 0) if usage else 0

        try:
            cost = litellm.cost_per_token(
                model=model_string,
                prompt_tokens=tokens_in,
                completion_tokens=tokens_out
            ).get("total_cost", 0.0)
        except Exception:
            cost = 0.0

        return LLMCallResult(
            content=content,
            model=model_string,
            provider=model_string.split("/")[0],
            latency_ms=int((time.time() - start) * 1000),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
        )

    except Exception as e:
        error_msg = str(e)
        logger.error(f"[LiteLLM] 调用失败: {model_string} -> {error_msg}")

        alias_config = MODEL_ALIASES.get(options.model_alias, {})
        fallbacks = alias_config.get("fallbacks", [])
        if fallbacks:
            logger.info(f"[LiteLLM] 尝试 fallback: {fallbacks[0]}")
            litellm_kwargs["model"] = fallbacks[0]
            try:
                response = await litellm.acompletion(**litellm_kwargs)
                content = response.choices[0].message.content or ""
                return LLMCallResult(
                    content=content,
                    model=fallbacks[0],
                    provider=fallbacks[0].split("/")[0],
                    latency_ms=int((time.time() - start) * 1000),
                    error=f"fallback_from_error: {error_msg}",
                )
            except Exception as fb_err:
                error_msg = f"fallback_error: {fb_err}"

        return LLMCallResult(
            content="", model=model_string,
            provider=model_string.split("/")[0],
            latency_ms=int((time.time() - start) * 1000),
            error=error_msg,
        )


def invoke(
    messages: list[dict],
    options: Optional[LLMCallOptions] = None,
) -> LLMCallResult:
    """同步调用 LLM"""
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(asyncio.run, ainvoke(messages, options))
                return future.result(timeout=(options.timeout if options else 120) + 10)
        return loop.run_until_complete(ainvoke(messages, options))
    except RuntimeError:
        return asyncio.run(ainvoke(messages, options))


async def aextract_fast(prompt: str, **kwargs) -> LLMCallResult:
    """快速抽取（异步）"""
    messages = [{"role": "user", "content": prompt}]
    opts = LLMCallOptions(model_alias="extract_fast", json_mode=True, **kwargs)
    return await ainvoke(messages, opts)


async def aextract_strong(prompt: str, **kwargs) -> LLMCallResult:
    """质量优先抽取（异步）"""
    messages = [{"role": "user", "content": prompt}]
    opts = LLMCallOptions(model_alias="extract_strong", json_mode=True, **kwargs)
    return await ainvoke(messages, opts)


async def ajudge(conflict_context: str, **kwargs) -> LLMCallResult:
    """冲突裁决（异步）"""
    messages = [{"role": "user", "content": conflict_context}]
    opts = LLMCallOptions(model_alias="judge_strong", json_mode=True, temperature=0.1, **kwargs)
    return await ainvoke(messages, opts)


def extract_fast(prompt: str, **kwargs) -> LLMCallResult:
    """快速抽取（同步）"""
    import asyncio
    try:
        return asyncio.run(aextract_fast(prompt, **kwargs))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(aextract_fast(prompt, **kwargs))
        finally:
            loop.close()


def extract_strong(prompt: str, **kwargs) -> LLMCallResult:
    """质量优先抽取（同步）"""
    import asyncio
    try:
        return asyncio.run(aextract_strong(prompt, **kwargs))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(aextract_strong(prompt, **kwargs))
        finally:
            loop.close()


def get_model_capabilities(alias: str) -> dict[str, Any]:
    """查询某个别名的模型能力"""
    return MODEL_ALIASES.get(alias, MODEL_ALIASES["extract_strong"]).copy()


def list_aliases() -> list[str]:
    """列出所有可用的模型别名"""
    return list(MODEL_ALIASES.keys())
