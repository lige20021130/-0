# 纳米酶文献提取系统（nanozyme-agent）

基于 FastAPI + 多智能体流水线的 PDF 结构化抽取；前端为 React（Vite）。

## 快速启动

1. **Python 3.10+**，创建虚拟环境并安装依赖：

   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **配置环境变量**：复制 `.env.example` 为 `.env`（若存在），或新建 `.env`，至少配置 LLM/视觉模型 API Key（见 `src/config/settings.py` 中的变量名）。

3. **启动后端**（项目根目录）：

   ```bash
   python start_server.py
   ```

   默认监听 `http://0.0.0.0:8000`，API 文档：`/docs`。

4. **启动前端**：

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

   若前端端口不是 `3000`，请在 `.env` 中设置 `CORS_ORIGINS`（例如 `http://localhost:5173`），否则浏览器会拦截跨域请求。

## 生产部署要点

- **反向代理**：已根据请求的 `Host` / `https` 生成 WebSocket 地址（`ws`/`wss`），部署时无需写死 `localhost`。
- **CORS**：通过环境变量 `CORS_ORIGINS` 配置（逗号分隔）；生产环境勿使用 `*` 与 `allow_credentials` 同时开启的宽松组合，需按实际前端域名配置。
- **并发**：`MAX_CONCURRENT_PAPERS` 限制同时抽取流水线数量（见 `src/config/settings.py`）；后台任务在进程内执行，进程重启会丢失任务，如需更高可用请引入任务队列（如 Celery/RQ）。
- **可选服务**：Neo4j、Elasticsearch、Chroma 等为可选；未启动时依赖代码应降级或跳过（以实际 Agent 实现为准）。

## 架构说明

详见 **`docs/ARCHITECTURE.md`**。摘要：

- **唯一对外主路径**：`Orchestrator`（五段顺序），落库为 **legacy schema**。
- **向内增强**：设置 `INGESTION_ENRICH_WITH_PARSER=true` 时，在 ingestion 后叠加 **`parse_pdf`** 富化章节与图注（不改变 API 路径）。
- **LangGraph**：`src/workflow/langgraph_pipeline.py` 为演进/实验；映射到同一套库表字段时使用 **`src.adapters.legacy_schema.pipeline_state_to_legacy_paper_dict`**，默认不挂 HTTP。
