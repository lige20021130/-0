"""
适配层：将 LangGraph / Evidence-first 状态映射为现有 Orchestrator + SQLite 使用的扁平 schema。

主 HTTP 路径仍以 Orchestrator 为准；本模块供脚本、实验或未来「子图替换」时复用。
"""

from src.adapters.legacy_schema import pipeline_state_to_legacy_paper_dict

__all__ = ["pipeline_state_to_legacy_paper_dict"]
