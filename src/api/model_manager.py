"""
模型配置管理器
- 内存中维护运行时模型配置（热切换，无需重启）
- 持久化到 .env 文件
- 提供 Ollama 本地模型发现
- 提供连通性测试
"""
from __future__ import annotations

import os
import re
import httpx
import json
import asyncio
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field, asdict
from loguru import logger

ENV_PATH = Path(__file__).parent.parent.parent / ".env"


# ─── 数据结构 ────────────────────────────────────────────────────

@dataclass
class ModelConfig:
    """运行时模型配置（内存热切换）"""
    # 主 LLM
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    zhipu_api_key: str = ""
    zhipu_model: str = "glm-4v-plus"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:9b"
    openai_compatible_api_key: str = ""
    openai_compatible_base_url: str = "http://127.0.0.1:1234/v1"
    openai_compatible_model: str = ""
    # ModelScope
    modelscope_api_key: str = ""
    modelscope_base_url: str = "https://api-inference.modelscope.cn/v1"
    modelscope_model: str = "ZhipuAI/GLM-5"
    # 视觉模型
    vision_model_provider: str = "ollama_glmocr"
    vision_model: str = "glm-ocr"

    def to_dict(self) -> dict:
        return asdict(self)


# ─── 全局单例 ─────────────────────────────────────────────────────

class ModelConfigStore:
    """
    全局模型配置存储，支持热切换。
    启动时从 .env 读取，切换后更新内存并可选择性持久化到 .env。
    """
    _instance: Optional["ModelConfigStore"] = None

    def __init__(self):
        self._config = ModelConfig()
        self._load_from_env()

    @classmethod
    def get(cls) -> "ModelConfigStore":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ── 读取 ──────────────────────────────────────────────────────

    def _load_from_env(self):
        """从 .env 文件加载配置到内存"""
        if not ENV_PATH.exists():
            logger.warning(f"[ModelManager] .env 文件不存在: {ENV_PATH}")
            return

        env_vars: dict[str, str] = {}
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, _, v = line.partition("=")
                env_vars[k.strip()] = v.strip()

        mapping = {
            "LLM_PROVIDER": "llm_provider",
            "LLM_MODEL": "llm_model",
            "OPENAI_API_KEY": "openai_api_key",
            "OPENAI_BASE_URL": "openai_base_url",
            "ANTHROPIC_API_KEY": "anthropic_api_key",
            "ZHIPU_API_KEY": "zhipu_api_key",
            "ZHIPU_MODEL": "zhipu_model",
            "OLLAMA_BASE_URL": "ollama_base_url",
            "OLLAMA_MODEL": "ollama_model",
            "OPENAI_COMPATIBLE_API_KEY": "openai_compatible_api_key",
            "OPENAI_COMPATIBLE_BASE_URL": "openai_compatible_base_url",
            "OPENAI_COMPATIBLE_MODEL": "openai_compatible_model",
            "MODELSCOPE_API_KEY": "modelscope_api_key",
            "MODELSCOPE_BASE_URL": "modelscope_base_url",
            "MODELSCOPE_MODEL": "modelscope_model",
            "VISION_MODEL_PROVIDER": "vision_model_provider",
            "VISION_MODEL": "vision_model",
        }
        for env_key, attr in mapping.items():
            if env_key in env_vars:
                setattr(self._config, attr, env_vars[env_key])

        logger.info(
            f"[ModelManager] 配置已加载: "
            f"LLM={self._config.llm_provider}/{self._config.llm_model}, "
            f"Vision={self._config.vision_model_provider}/{self._config.vision_model}"
        )

    def current(self) -> ModelConfig:
        return self._config

    def current_dict(self) -> dict:
        return self._config.to_dict()

    # ── 切换 ──────────────────────────────────────────────────────

    def switch_llm(
        self,
        provider: str,
        model: str,
        api_key: str = "",
        base_url: str = "",
        persist: bool = True,
    ):
        """切换主 LLM 配置"""
        self._config.llm_provider = provider
        self._config.llm_model = model

        if api_key:
            if provider == "openai":
                self._config.openai_api_key = api_key
            elif provider == "anthropic":
                self._config.anthropic_api_key = api_key
            elif provider == "zhipu":
                self._config.zhipu_api_key = api_key
            elif provider == "openai_compatible":
                self._config.openai_compatible_api_key = api_key
            elif provider == "modelscope":
                self._config.modelscope_api_key = api_key

        if base_url:
            if provider == "openai":
                self._config.openai_base_url = base_url
            elif provider == "ollama":
                self._config.ollama_base_url = base_url
            elif provider == "openai_compatible":
                self._config.openai_compatible_base_url = base_url
            elif provider == "modelscope":
                self._config.modelscope_base_url = base_url

        if provider == "ollama":
            self._config.ollama_model = model
        if provider == "openai_compatible":
            self._config.openai_compatible_model = model
        if provider == "modelscope":
            self._config.modelscope_model = model

        if persist:
            self._persist()

        logger.info(f"[ModelManager] LLM 已切换: {provider}/{model}")

    def switch_vision(
        self,
        provider: str,
        model: str,
        persist: bool = True,
    ):
        """切换视觉模型配置"""
        self._config.vision_model_provider = provider
        self._config.vision_model = model
        if persist:
            self._persist()
        logger.info(f"[ModelManager] 视觉模型已切换: {provider}/{model}")

    def update_api_key(self, provider: str, api_key: str, persist: bool = True):
        """仅更新 API Key"""
        if provider == "openai":
            self._config.openai_api_key = api_key
        elif provider == "anthropic":
            self._config.anthropic_api_key = api_key
        elif provider == "zhipu":
            self._config.zhipu_api_key = api_key
        elif provider == "openai_compatible":
            self._config.openai_compatible_api_key = api_key
        elif provider == "modelscope":
            self._config.modelscope_api_key = api_key
        if persist:
            self._persist()
        logger.info(f"[ModelManager] {provider} API Key 已更新")

    # ── 持久化 ────────────────────────────────────────────────────

    def _persist(self):
        """将内存配置写回 .env 文件（保留注释和其他配置）"""
        try:
            if ENV_PATH.exists():
                lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
            else:
                lines = []

            updates = {
                "LLM_PROVIDER": self._config.llm_provider,
                "LLM_MODEL": self._config.llm_model,
                "OPENAI_API_KEY": self._config.openai_api_key,
                "OPENAI_BASE_URL": self._config.openai_base_url,
                "ANTHROPIC_API_KEY": self._config.anthropic_api_key,
                "ZHIPU_API_KEY": self._config.zhipu_api_key,
                "ZHIPU_MODEL": self._config.zhipu_model,
                "OLLAMA_BASE_URL": self._config.ollama_base_url,
                "OLLAMA_MODEL": self._config.ollama_model,
                "OPENAI_COMPATIBLE_API_KEY": self._config.openai_compatible_api_key,
                "OPENAI_COMPATIBLE_BASE_URL": self._config.openai_compatible_base_url,
                "OPENAI_COMPATIBLE_MODEL": self._config.openai_compatible_model,
                "MODELSCOPE_API_KEY": self._config.modelscope_api_key,
                "MODELSCOPE_BASE_URL": self._config.modelscope_base_url,
                "MODELSCOPE_MODEL": self._config.modelscope_model,
                "VISION_MODEL_PROVIDER": self._config.vision_model_provider,
                "VISION_MODEL": self._config.vision_model,
            }

            updated_keys = set()
            new_lines = []
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    new_lines.append(line)
                    continue
                if "=" in stripped:
                    key = stripped.split("=")[0].strip()
                    if key in updates:
                        new_lines.append(f"{key}={updates[key]}")
                        updated_keys.add(key)
                        continue
                new_lines.append(line)

            # 追加未在 .env 中出现的新 key
            for key, val in updates.items():
                if key not in updated_keys:
                    new_lines.append(f"{key}={val}")

            ENV_PATH.write_text("\n".join(new_lines), encoding="utf-8")
            logger.info("[ModelManager] .env 已更新")
        except Exception as e:
            logger.error(f"[ModelManager] 持久化失败: {e}")


# ─── 模型目录（静态预设） ──────────────────────────────────────────

PRESET_MODELS = {
    "openai": {
        "provider": "openai",
        "label": "OpenAI",
        "type": "cloud",
        "models": [
            {"id": "gpt-4o", "name": "GPT-4o", "desc": "最强多模态，推荐"},
            {"id": "gpt-4o-mini", "name": "GPT-4o Mini", "desc": "速度快，成本低"},
            {"id": "gpt-4-turbo", "name": "GPT-4 Turbo", "desc": "长上下文"},
            {"id": "gpt-3.5-turbo", "name": "GPT-3.5 Turbo", "desc": "经济型"},
        ]
    },
    "anthropic": {
        "provider": "anthropic",
        "label": "Anthropic",
        "type": "cloud",
        "models": [
            {"id": "claude-opus-4-5", "name": "Claude Opus 4.5", "desc": "最强推理"},
            {"id": "claude-sonnet-4-5", "name": "Claude Sonnet 4.5", "desc": "均衡首选"},
            {"id": "claude-haiku-3-5", "name": "Claude Haiku 3.5", "desc": "速度最快"},
        ]
    },
    "zhipu": {
        "provider": "zhipu",
        "label": "智谱AI",
        "type": "cloud",
        "models": [
            {"id": "glm-4", "name": "GLM-4", "desc": "旗舰中文模型"},
            {"id": "glm-4-plus", "name": "GLM-4 Plus", "desc": "增强版"},
            {"id": "glm-4-flash", "name": "GLM-4 Flash", "desc": "极速，免费"},
            {"id": "glm-z1-flash", "name": "GLM-Z1 Flash", "desc": "推理模型，免费"},
        ]
    },
    "modelscope": {
        "provider": "modelscope",
        "label": "魔搭社区",
        "type": "cloud",
        "models": [
            {"id": "ZhipuAI/GLM-5", "name": "GLM-5", "desc": "旗舰多模态，文档理解强"},
            {"id": "ZhipuAI/GLM-4", "name": "GLM-4", "desc": "通用旗舰"},
        ]
    },
    "ollama": {
        "provider": "ollama",
        "label": "Ollama 本地",
        "type": "local",
        "models": []  # 动态发现
    },
    "openai_compatible": {
        "provider": "openai_compatible",
        "label": "OpenAI Compatible",
        "type": "local",
        "models": []
    },
    "vision": {
        "label": "视觉模型",
        "groups": [
            {
                "provider": "ollama_glmocr",
                "label": "本地 GLM-OCR",
                "type": "local",
                "models": [{"id": "glm-ocr", "name": "GLM-OCR", "desc": "本地 OCR，需 Ollama v0.18+"}]
            },
            {
                "provider": "zhipu",
                "label": "智谱 GLM-4V",
                "type": "cloud",
                "models": [
                    {"id": "glm-4v-plus", "name": "GLM-4V Plus", "desc": "图表理解最优"},
                    {"id": "glm-4v", "name": "GLM-4V", "desc": "标准版"},
                ]
            },
            {
                "provider": "openai",
                "label": "GPT-4o Vision",
                "type": "cloud",
                "models": [
                    {"id": "gpt-4o", "name": "GPT-4o", "desc": "多模态理解"},
                ]
            }
        ]
    }
}


# ─── Ollama 动态发现 ───────────────────────────────────────────────

async def discover_ollama_models(base_url: str = "http://localhost:11434") -> list[dict]:
    """调用 Ollama API 动态获取已安装模型列表"""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = []
            for m in data.get("models", []):
                name = m.get("name", "")
                size_gb = round(m.get("size", 0) / 1e9, 1)
                models.append({
                    "id": name,
                    "name": name,
                    "desc": f"{size_gb} GB",
                    "size_gb": size_gb,
                })
            return models
    except Exception as e:
        logger.warning(f"[ModelManager] Ollama 发现失败: {e}")
        return []


def _normalize_openai_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/models"):
        url = url[: -len("/models")]
    if not url.endswith("/v1"):
        url = f"{url}/v1"
    return url


async def discover_openai_compatible_models(base_url: str, api_key: str = "") -> list[dict]:
    """发现 OpenAI-compatible 服务的模型列表，如 LM Studio / vLLM / llama.cpp / LocalAI。"""
    url = _normalize_openai_base_url(base_url)
    if not url:
        return []

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{url}/models", headers=headers)
            resp.raise_for_status()
            data = resp.json()
            models = []
            for item in data.get("data", []):
                model_id = item.get("id", "")
                if not model_id:
                    continue
                models.append({
                    "id": model_id,
                    "name": model_id,
                    "desc": item.get("owned_by", "openai-compatible"),
                })
            return models
    except Exception as e:
        logger.warning(f"[ModelManager] OpenAI-compatible 发现失败: {base_url} -> {e}")
        return []


async def scan_local_model_runtimes() -> list[dict]:
    candidates = [
        {"runtime": "ollama", "label": "Ollama", "provider": "ollama", "base_url": "http://127.0.0.1:11434"},
        {"runtime": "lmstudio", "label": "LM Studio", "provider": "openai_compatible", "base_url": "http://127.0.0.1:1234/v1"},
        {"runtime": "vllm", "label": "vLLM", "provider": "openai_compatible", "base_url": "http://127.0.0.1:8000/v1"},
        {"runtime": "llamacpp", "label": "llama.cpp", "provider": "openai_compatible", "base_url": "http://127.0.0.1:8080/v1"},
        {"runtime": "textgen", "label": "Text Generation WebUI", "provider": "openai_compatible", "base_url": "http://127.0.0.1:5000/v1"},
    ]

    discovered: list[dict] = []
    for candidate in candidates:
        if candidate["provider"] == "ollama":
            models = await discover_ollama_models(candidate["base_url"])
        else:
            models = await discover_openai_compatible_models(candidate["base_url"])
        if models:
            discovered.append({**candidate, "models": models})
    return discovered


# ─── 连通性测试 ───────────────────────────────────────────────────

async def test_connection(provider: str, model: str, api_key: str = "", base_url: str = "") -> dict:
    """
    快速测试指定 provider/model 的连通性
    返回 {ok: bool, latency_ms: int, message: str}
    """
    import time
    start = time.monotonic()

    try:
        if provider == "ollama" or provider == "ollama_glmocr":
            url = base_url or "http://localhost:11434"
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{url}/api/tags")
                resp.raise_for_status()
                models = [m["name"] for m in resp.json().get("models", [])]
                target = model.split(":")[0]  # 匹配 glm-ocr:latest 中的 glm-ocr
                found = any(m.startswith(target) for m in models)
                latency = int((time.monotonic() - start) * 1000)
                if found:
                    return {"ok": True, "latency_ms": latency, "message": f"模型 {model} 已就绪"}
                else:
                    return {"ok": False, "latency_ms": latency, "message": f"Ollama 在线，但未找到模型 {model}，已有: {models}"}

        elif provider == "openai":
            key = api_key or ModelConfigStore.get().current().openai_api_key
            url = base_url or ModelConfigStore.get().current().openai_base_url
            if not key or key.startswith("sk-your"):
                return {"ok": False, "latency_ms": 0, "message": "API Key 未配置"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{url}/models",
                    headers={"Authorization": f"Bearer {key}"}
                )
                resp.raise_for_status()
                latency = int((time.monotonic() - start) * 1000)
                return {"ok": True, "latency_ms": latency, "message": "连接成功"}

        elif provider == "modelscope":
            key = api_key or ModelConfigStore.get().current().modelscope_api_key
            url = _normalize_openai_base_url(base_url or ModelConfigStore.get().current().modelscope_base_url)
            if not key:
                return {"ok": False, "latency_ms": 0, "message": "ModelScope API Key 未配置"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{url}/models",
                    headers={"Authorization": f"Bearer {key}"}
                )
                resp.raise_for_status()
                latency = int((time.monotonic() - start) * 1000)
                return {"ok": True, "latency_ms": latency, "message": "连接成功"}

        elif provider == "openai_compatible":
            url = _normalize_openai_base_url(base_url or ModelConfigStore.get().current().openai_compatible_base_url)
            key = api_key or ModelConfigStore.get().current().openai_compatible_api_key
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{url}/models", headers=headers)
                resp.raise_for_status()
                latency = int((time.monotonic() - start) * 1000)
                return {"ok": True, "latency_ms": latency, "message": "连接成功"}

        elif provider == "zhipu":
            key = api_key or ModelConfigStore.get().current().zhipu_api_key
            if not key or key.startswith("your-"):
                return {"ok": False, "latency_ms": 0, "message": "智谱 API Key 未配置"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    "https://open.bigmodel.cn/api/paas/v4/models",
                    headers={"Authorization": f"Bearer {key}"}
                )
                resp.raise_for_status()
                latency = int((time.monotonic() - start) * 1000)
                return {"ok": True, "latency_ms": latency, "message": "连接成功"}

        elif provider == "anthropic":
            key = api_key or ModelConfigStore.get().current().anthropic_api_key
            if not key or key.startswith("sk-ant-your"):
                return {"ok": False, "latency_ms": 0, "message": "Anthropic API Key 未配置"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    "https://api.anthropic.com/v1/models",
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01"}
                )
                resp.raise_for_status()
                latency = int((time.monotonic() - start) * 1000)
                return {"ok": True, "latency_ms": latency, "message": "连接成功"}

        else:
            return {"ok": False, "latency_ms": 0, "message": f"未知 provider: {provider}"}

    except httpx.ConnectError:
        return {"ok": False, "latency_ms": 0, "message": "连接失败：服务不可达"}
    except httpx.HTTPStatusError as e:
        return {"ok": False, "latency_ms": 0, "message": f"HTTP {e.response.status_code}: 认证失败或接口错误"}
    except Exception as e:
        return {"ok": False, "latency_ms": 0, "message": str(e)}


# ─── 单例 ──────────────────────────────────────────────────────────
model_config_store = ModelConfigStore.get()
