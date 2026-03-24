from __future__ import annotations

import json
from typing import Any, Literal

from loguru import logger
from openai import OpenAI

from src.api.model_manager import model_config_store


OPENAI_COMPATIBLE_PROVIDERS = {
    "openai",
    "zhipu",
    "modelscope",
    "ollama",
    "openai_compatible",
}


def normalize_openai_base_url(base_url: str | None) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/models"):
        url = url[: -len("/models")]
    if not url.endswith("/v1"):
        url = f"{url}/v1"
    return url


def get_active_provider_config() -> dict[str, str]:
    cfg = model_config_store.current()
    provider = cfg.llm_provider

    if provider == "openai":
        return {
            "provider": provider,
            "model": cfg.llm_model,
            "api_key": cfg.openai_api_key,
            "base_url": normalize_openai_base_url(cfg.openai_base_url),
        }
    if provider == "zhipu":
        return {
            "provider": provider,
            "model": cfg.llm_model or cfg.zhipu_model,
            "api_key": cfg.zhipu_api_key,
            "base_url": normalize_openai_base_url("https://open.bigmodel.cn/api/paas/v4/"),
        }
    if provider == "modelscope":
        return {
            "provider": provider,
            "model": cfg.llm_model or cfg.modelscope_model,
            "api_key": cfg.modelscope_api_key,
            "base_url": normalize_openai_base_url(cfg.modelscope_base_url),
        }
    if provider == "ollama":
        return {
            "provider": provider,
            "model": cfg.llm_model or cfg.ollama_model,
            "api_key": "ollama",
            "base_url": normalize_openai_base_url(cfg.ollama_base_url),
        }
    if provider == "openai_compatible":
        return {
            "provider": provider,
            "model": cfg.llm_model or cfg.openai_compatible_model,
            "api_key": cfg.openai_compatible_api_key or "placeholder",
            "base_url": normalize_openai_base_url(cfg.openai_compatible_base_url),
        }
    return {
        "provider": provider,
        "model": cfg.llm_model,
        "api_key": cfg.openai_api_key,
        "base_url": normalize_openai_base_url(cfg.openai_base_url),
    }


def create_chat_client() -> tuple[OpenAI, str, str]:
    config = get_active_provider_config()
    provider = config["provider"]
    if provider not in OPENAI_COMPATIBLE_PROVIDERS:
        raise ValueError(f"Provider {provider} is not supported by structured_llm")
    client = OpenAI(
        api_key=config["api_key"] or "placeholder",
        base_url=config["base_url"] or None,
    )
    return client, config["model"], provider


def extract_json_fragment(text: str) -> str:
    candidate = (text or "").strip()
    if not candidate:
        raise ValueError("Empty model response")

    if candidate.startswith("```"):
        parts = candidate.split("```")
        if len(parts) >= 3:
            candidate = parts[1]
            if candidate.startswith("json"):
                candidate = candidate[4:]
            candidate = candidate.strip()

    decoder = json.JSONDecoder()
    for index, char in enumerate(candidate):
        if char not in "[{":
            continue
        try:
            _, end = decoder.raw_decode(candidate[index:])
            return candidate[index : index + end]
        except json.JSONDecodeError:
            continue

    raise ValueError(f"No JSON fragment found in model response: {candidate[:200]}")


def parse_json_response(text: str, expected: Literal["object", "array"]) -> dict[str, Any] | list[Any]:
    fragment = extract_json_fragment(text)
    parsed = json.loads(fragment)

    if expected == "array":
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for key in ("items", "data", "results", "kinetics"):
                value = parsed.get(key)
                if isinstance(value, list):
                    return value
        raise ValueError("Expected JSON array response")

    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object response")
    return parsed


def complete_structured_json(
    prompt: str,
    *,
    expected: Literal["object", "array"] = "object",
    temperature: float = 0.0,
    max_tokens: int = 2048,
) -> dict[str, Any] | list[Any]:
    client, model, provider = create_chat_client()

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if expected == "object" and provider != "ollama":
        kwargs["response_format"] = {"type": "json_object"}

    response = client.chat.completions.create(**kwargs)
    choice = response.choices[0] if getattr(response, "choices", None) else None
    message = choice.message if choice else None
    content = message.content if message else None
    if not content:
        raw = response.model_dump() if hasattr(response, "model_dump") else str(response)
        raise ValueError(f"Model returned empty content: {raw}")

    try:
        return parse_json_response(content, expected=expected)
    except Exception as exc:
        logger.warning(f"[structured_llm] JSON parse retry path triggered: {exc}")
        return parse_json_response(content.replace("\u0000", ""), expected=expected)
