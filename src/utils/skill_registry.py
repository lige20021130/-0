"""
纳米酶文献抽取技能系统

设计原则（Skill-first）：
- 每个 skill 是一个独立的能力包，可单独测试、替换、版本化
- 不绑死 agent 框架，内部用适配器，外部可暴露 MCP
- 目录结构：skill.yaml / prompt.md / schema.json / validators.py / tests/

技能目录结构：
  skills/
    nanzyme_text_extract/
    nanzyme_table_extract/
    nanzyme_kinetics_figure/
    nanzyme_conflict_adjud/
    nanzyme_normalize/
    nanzyme_validate/
"""

from __future__ import annotations

import json
import os
import re
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field
from loguru import logger


@dataclass
class SkillConfig:
    """Skill 配置（从 skill.yaml 解析）"""
    name: str
    version: str
    description: str
    skill_dir: Path

    target_nodes: list[str] = field(default_factory=list)
    supported_models: list[str] = field(default_factory=list)
    fallback_skill: Optional[str] = None

    timeout_seconds: int = 60
    max_retries: int = 1
    retry_delay_seconds: int = 5

    trigger_keywords: list[str] = field(default_factory=list)
    min_priority_score: float = 0.5

    enabled: bool = True

    input_schema_file: str = "schema.json"
    output_schema_file: str = "schema.json"


@dataclass
class SkillResult:
    """Skill 执行结果"""
    skill_name: str
    version: str
    success: bool
    data: dict[str, Any]
    confidence: float = 0.0
    error: Optional[str] = None
    latency_ms: int = 0
    cost_usd: float = 0.0
    model_used: Optional[str] = None
    prompt_version: Optional[str] = None
    retry_count: int = 0


class SkillRegistry:
    """技能注册表"""

    def __init__(self, skills_root: Optional[str] = None):
        if skills_root is None:
            candidates = [
                Path(__file__).parent.parent.parent / "skills",
                Path.cwd() / "skills",
            ]
            for candidate in candidates:
                if candidate.exists():
                    skills_root = str(candidate)
                    break
            if skills_root is None:
                skills_root = str(Path.cwd() / "skills")

        self.skills_root = Path(skills_root)
        self.skills: dict[str, SkillConfig] = {}
        self._prompt_cache: dict[str, str] = {}
        self._schema_cache: dict[str, dict] = {}
        self._hash_cache: dict[str, str] = {}
        self._load_all()

    def _load_all(self) -> None:
        if not self.skills_root.exists():
            logger.warning(f"[SkillRegistry] Skills 目录不存在: {self.skills_root}")
            return

        for skill_dir in self.skills_root.iterdir():
            if not skill_dir.is_dir():
                continue
            config_file = skill_dir / "skill.yaml"
            if not config_file.exists():
                continue
            try:
                skill = self._load_skill_config(skill_dir)
                self.skills[skill.name] = skill
                logger.info(f"[SkillRegistry] 已加载 skill: {skill.name} v{skill.version}")
            except Exception as e:
                logger.warning(f"[SkillRegistry] 加载 skill 失败 {skill_dir.name}: {e}")

    def _load_skill_config(self, skill_dir: Path) -> SkillConfig:
        try:
            import yaml
        except ImportError:
            logger.warning("PyYAML 未安装，跳过 skill 加载")
            raise ImportError("PyYAML required")

        config_file = skill_dir / "skill.yaml"
        with open(config_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        return SkillConfig(
            name=data["name"],
            version=data["version"],
            description=data.get("description", ""),
            skill_dir=skill_dir,
            target_nodes=data.get("target_nodes", []),
            supported_models=data.get("supported_models", []),
            fallback_skill=data.get("fallback_skill"),
            timeout_seconds=data.get("timeout_seconds", 60),
            max_retries=data.get("max_retries", 1),
            retry_delay_seconds=data.get("retry_delay_seconds", 5),
            input_schema_file=data.get("input_schema_file", "schema.json"),
            output_schema_file=data.get("output_schema_file", "schema.json"),
            trigger_keywords=data.get("trigger_keywords", []),
            min_priority_score=data.get("min_priority_score", 0.5),
            enabled=data.get("enabled", True),
        )

    def get(self, name: str) -> Optional[SkillConfig]:
        return self.skills.get(name)

    def list_skills(self) -> list[SkillConfig]:
        return [s for s in self.skills.values() if s.enabled]

    def get_prompt(self, skill_name: str, variant: str = "default") -> str:
        cache_key = f"{skill_name}:{variant}"
        if cache_key in self._prompt_cache:
            return self._prompt_cache[cache_key]

        skill = self.skills.get(skill_name)
        if not skill:
            raise ValueError(f"Skill 不存在: {skill_name}")

        prompt_file = skill.skill_dir / f"prompt_{variant}.md"
        if not prompt_file.exists():
            prompt_file = skill.skill_dir / "prompt.md"

        if not prompt_file.exists():
            logger.warning(f"[SkillRegistry] prompt 文件不存在: {prompt_file}")
            return ""

        with open(prompt_file, "r", encoding="utf-8") as f:
            content = f.read()

        self._hash_cache[cache_key] = hashlib.md5(content.encode()).hexdigest()[:8]
        self._prompt_cache[cache_key] = content
        return content

    def get_schema(self, skill_name: str, which: str = "output") -> dict:
        cache_key = f"{skill_name}:{which}"
        if cache_key in self._schema_cache:
            return self._schema_cache[cache_key]

        skill = self.skills.get(skill_name)
        if not skill:
            return {}

        schema_file = skill.skill_dir / (
            skill.output_schema_file if which == "output" else skill.input_schema_file
        )
        if not schema_file.exists():
            return {}

        with open(schema_file, "r", encoding="utf-8") as f:
            schema = json.load(f)

        self._schema_cache[cache_key] = schema
        return schema

    def get_prompt_hash(self, skill_name: str, variant: str = "default") -> str:
        cache_key = f"{skill_name}:{variant}"
        return self._hash_cache.get(cache_key, "unknown")

    def should_trigger(self, skill_name: str, block_text: str, priority_score: float) -> bool:
        skill = self.skills.get(skill_name)
        if not skill or not skill.enabled:
            return False
        if priority_score < skill.min_priority_score:
            return False
        text_lower = block_text.lower()
        for keyword in skill.trigger_keywords:
            if keyword.lower() in text_lower:
                return True
        return False

    async def execute(
        self,
        skill_name: str,
        context: dict[str, Any],
        variant: str = "default",
        llm_callable=None,
    ) -> SkillResult:
        import time
        skill = self.skills.get(skill_name)
        if not skill:
            return SkillResult(skill_name=skill_name, version="", success=False, data={}, error=f"Skill 不存在: {skill_name}")

        start = time.time()
        retry_count = 0
        prompt_template = self.get_prompt(skill_name, variant)
        prompt_hash = self.get_prompt_hash(skill_name, variant)

        try:
            prompt = prompt_template.format(**context)
        except Exception:
            prompt = prompt_template

        output_schema = self.get_schema(skill_name, "output")

        for attempt in range(skill.max_retries + 1):
            try:
                if llm_callable:
                    result = await llm_callable(prompt=prompt, schema=output_schema, skill_name=skill_name)
                    content = result.content if hasattr(result, "content") else str(result)
                else:
                    content = "{}"

                latency_ms = int((time.time() - start) * 1000)
                cost_usd = result.cost_usd if hasattr(result, "cost_usd") else 0.0
                model_used = result.model if hasattr(result, "model") else None

                try:
                    data = json.loads(content) if content.strip().startswith(("{", "[")) else {}
                except Exception:
                    data = {}

                confidence = self._estimate_confidence(data)
                return SkillResult(
                    skill_name=skill_name,
                    version=skill.version,
                    success=True,
                    data=data,
                    confidence=confidence,
                    latency_ms=latency_ms,
                    cost_usd=cost_usd,
                    model_used=model_used,
                    prompt_version=prompt_hash,
                    retry_count=retry_count,
                )

            except Exception as e:
                retry_count = attempt + 1
                if attempt < skill.max_retries:
                    logger.warning(f"[SkillRegistry] {skill_name} 执行失败，重试 {attempt+1}/{skill.max_retries}: {e}")
                    import asyncio
                    await asyncio.sleep(skill.retry_delay_seconds)
                else:
                    return SkillResult(
                        skill_name=skill_name, version=skill.version,
                        success=False, data={}, error=str(e),
                        latency_ms=int((time.time() - start) * 1000),
                        retry_count=retry_count,
                    )

    def _estimate_confidence(self, data: dict) -> float:
        confidence = 0.0
        count = 0
        explicit_fields = [
            "chemical_formula_raw", "enzyme_type", "km_raw_value",
            "vmax_raw_value", "substrate", "ph", "temperature_c",
        ]
        for field_name in explicit_fields:
            if data.get(field_name):
                confidence += 1.0
                count += 1
        total_keys = len(data)
        non_null = sum(1 for v in data.values() if v is not None and v != "")
        if total_keys > 0:
            confidence += (non_null / total_keys) * 2.0
            count += 1
        return round(min(confidence / max(count, 1), 1.0), 2)


def create_default_skills(skills_root: str) -> None:
    """在指定目录创建默认 skill 目录结构"""
    root = Path(skills_root)
    root.mkdir(parents=True, exist_ok=True)

    default_skills = {
        "nanzyme_text_extract": {
            "description": "从正文段落中抽取纳米酶结构化信息",
            "target_nodes": ["text_extract"],
            "trigger_keywords": ["nanozyme", "km", "vmax", "peroxidase", "catalase", "michaelis", "tmb", "h2o2"],
            "min_priority_score": 0.8,
        },
        "nanzyme_table_extract": {
            "description": "从表格中抽取纳米酶结构化信息",
            "target_nodes": ["table_extract"],
            "trigger_keywords": ["km", "vmax", "kcat", "michaelis", "lineweaver"],
            "min_priority_score": 0.5,
        },
        "nanzyme_kinetics_figure": {
            "description": "从图表图像中提取动力学参数（保守策略）",
            "target_nodes": ["figure_extract"],
            "trigger_keywords": ["kinetic", "michaelis", "lineweaver", "km", "vmax"],
            "min_priority_score": 0.3,
        },
        "nanzyme_conflict_adjud": {
            "description": "冲突检测与裁决（正文 vs 表格 vs 图表）",
            "target_nodes": ["adjudicate"],
            "trigger_keywords": [],
            "min_priority_score": 0.0,
        },
        "nanzyme_normalize": {
            "description": "单位归一化（Km -> mM, Vmax -> uM/s）",
            "target_nodes": ["validate_normalize"],
            "trigger_keywords": [],
            "min_priority_score": 0.0,
        },
    }

    for skill_name, skill_data in default_skills.items():
        skill_dir = root / skill_name
        skill_dir.mkdir(exist_ok=True)

        # skill.yaml
        try:
            import yaml
            with open(skill_dir / "skill.yaml", "w", encoding="utf-8") as f:
                yaml.dump({
                    "name": skill_name,
                    "version": "1.0.0",
                    "description": skill_data["description"],
                    "target_nodes": skill_data["target_nodes"],
                    "supported_models": ["extract_strong", "extract_fast"],
                    "timeout_seconds": 60,
                    "max_retries": 1,
                    "trigger_keywords": skill_data["trigger_keywords"],
                    "min_priority_score": skill_data["min_priority_score"],
                    "enabled": True,
                }, f, allow_unicode=True)
        except ImportError:
            pass

        # schema.json
        with open(skill_dir / "schema.json", "w", encoding="utf-8") as f:
            json.dump({
                "type": "object",
                "properties": {
                    "materials": {"type": "array", "items": {"type": "object", "properties": {
                        "chemical_formula_raw": {"type": "string"},
                        "morphology": {"type": "string"},
                        "size_nm": {"type": "number"},
                    }, "required": []}},
                    "assays": {"type": "array", "items": {"type": "object", "properties": {
                        "enzyme_type": {"type": "string"},
                        "substrate": {"type": "string"},
                        "km_raw_value": {"type": "number"},
                        "km_raw_unit": {"type": "string"},
                        "vmax_raw_value": {"type": "number"},
                        "vmax_raw_unit": {"type": "string"},
                        "ph": {"type": "number"},
                        "temperature_c": {"type": "number"},
                        "evidence_snippet": {"type": "string"},
                        "evidence_page": {"type": "integer"},
                    }, "required": []}},
                },
            }, f, indent=2)

        # prompt.md
        with open(skill_dir / "prompt.md", "w", encoding="utf-8") as f:
            f.write("# 纳米酶文本抽取 Skill\n\n")
            f.write("## 任务\n从给定文本中抽取纳米酶的结构化信息。\n\n")
            f.write("## 输出格式\n返回 JSON，包含 materials 和 assays 两个数组。\n\n")
            f.write("## 重要规则\n1. 只抽取原文明确说出的值，不确定写 null\n2. Km/Vmax 必须给出 substrate\n3. 保留原文单位\n")

        # validators.py
        with open(skill_dir / "validators.py", "w", encoding="utf-8") as f:
            f.write(f'"""Skill 字段校验器：{skill_name}"""\n')
            f.write("from typing import Any\n\n")
            f.write("def validate(data: dict[str, Any]) -> tuple[bool, str]:\n")
            f.write('    """校验 skill 输出，返回 (is_valid, error_message)"""\n')
            f.write("    if not data:\n")
            f.write('        return False, "空输出"\n')
            f.write("    return True, \"\"\n")

        (skill_dir / "tests").mkdir(exist_ok=True)
        (skill_dir / "tests" / ".gitkeep").touch()

    logger.info(f"[SkillRegistry] 已创建 {len(default_skills)} 个默认 skill: {skills_root}")


_global_registry: Optional[SkillRegistry] = None

def get_skill_registry() -> SkillRegistry:
    global _global_registry
    if _global_registry is None:
        _global_registry = SkillRegistry()
    return _global_registry
