# 架构路线（单人课题 / 单一产品路径）

## 对外主路径（唯一 HTTP 产品语义）

- **Orchestrator**：`ingestion → text_mining → vision_analyst → validator_fusion → database`
- **数据落库**：`database_agent` 使用的 **legacy 扁平 schema**（`papers` / `nanozyme_data` 等），与前端、导出一致。

## 向内增强（不增加第二条 HTTP 流水线）

1. **解析富化（可选）**  
   环境变量 `INGESTION_ENRICH_WITH_PARSER=true` 时，在 Crew ingestion 成功后调用统一 **`parse_pdf`**，用更长章节文本覆盖、并为图表补充 **caption**，再进入 text_mining / vision。  
   解析器优先级仍由环境变量 **`PARSER_PREFERRED`**（`auto` / `pymupdf` / `docling` / `mineru`）控制。

2. **LangGraph 演进**  
   `src/workflow/langgraph_pipeline.py` 保留为 **Evidence-first** 实验管线；与主库表并存。  
   若离线跑通 `run_extraction()`，可用 **`src.adapters.legacy_schema.pipeline_state_to_legacy_paper_dict`** 将 `PipelineState` **映射为与 Orchestrator 相同的 dict**，再调用 `run_database_save` 或做对比实验——**不默认接入 HTTP**，避免双写与双倍 LLM 成本。

## 模块索引

| 模块 | 角色 |
|------|------|
| `src/orchestrator.py` | 唯一在线编排 |
| `src/ingestion/parser_enrich.py` | 可选解析富化 |
| `src/adapters/legacy_schema.py` | LangGraph → legacy dict |
| `src/workflow/langgraph_pipeline.py` | 演进 / 论文实验 |

基础设施（队列、多实例）仅在真有负载时再加重；默认单机 BackgroundTasks 即可。
