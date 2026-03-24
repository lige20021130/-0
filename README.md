# 纳米酶文献结构化抽取系统

`nanozyme-agent` 是一个面向纳米酶科研论文的结构化抽取系统。它从 PDF 文献中提取材料、活性、动力学、应用等信息，结合文本与图像证据做校验与融合，最后通过 API、前端页面和导出能力提供查询、复核和管理。

## 核心能力

- PDF 文献上传、解析与流程编排
- 文本抽取、图像分析、证据校验与字段融合
- SQLite 持久化、结构化导出、人工复核任务
- 模型切换、系统状态监控、前端可视化操作台

## 技术栈

- 后端：FastAPI、Pydantic、SQLAlchemy、SQLite
- 抽取与编排：CrewAI、LangGraph（实验路径）、自定义 evidence-first pipeline
- PDF/OCR：PyMuPDF、pdfplumber、OpenCV、Pillow、pytesseract
- 前端：React 18、Vite、TypeScript、React Router、React Query、Zustand

## 目录结构

```text
src/
  api/          HTTP API、WebSocket、模型管理、导出与审核接口
  agents/       ingestion / text mining / vision / validator / database agents
  pipeline/     evidence-first 抽取、召回、字段提取、校验器
  storage/      canonical 存储、legacy 导出、review task 持久化
  workflow/     LangGraph 实验工作流
frontend/
  src/
    components/ 通用布局与组件
    pages/      Dashboard、Upload、Process、Data、Models、Reviews、Skills
tests/          后端测试
scripts/        脚本与 smoke 测试
data/           运行数据目录
```

## 快速启动

### 1. 后端环境

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

按需配置 `.env`，至少补齐模型相关的 API Key 和运行配置。核心环境变量定义见 `src/config/settings.py`。

### 2. 启动后端

```bash
python start_server.py
```

默认地址：

- API: `http://127.0.0.1:8000`
- 文档: `http://127.0.0.1:8000/docs`

### 3. 启动前端

```bash
cd frontend
npm install
npm run dev
```

如前端端口不是默认值，请同步配置 `CORS_ORIGINS`。

## 常用验证

前端：

```bash
cd frontend
npm test
npm run build
```

后端示例：

```bash
python -m pytest -q tests/test_pdf_parser_smoke.py
```

## GitHub 仓库约定

- 默认分支：`main`
- 发布标签：`vX.Y.Z`
- 大体积目录不进入仓库：`ocr/`、`artifacts/`、`.skillhub-kit/`

## 日常更新并上传到 GitHub

每次正常更新，按下面流程即可：

```bash
git checkout main
git pull --rebase origin main
git status
git add .
git commit -m "你的变更说明"
git push origin main
```

建议：

- 提交前先跑最小必要测试
- 提交信息尽量写清楚变更意图
- 不要把本地模型、大文件产物和临时目录重新纳入版本控制

## Release 流程

仓库内已经提供 GitHub Actions 发布流程：`.github/workflows/release.yml`。

它的规则是：

- 当你推送 `v*` 格式的标签时，GitHub 会自动创建一个 Release
- Release 使用 GitHub 自动生成的发布说明
- 也支持在 GitHub Actions 页面手动触发

发布一个新版本的步骤：

```bash
git checkout main
git pull --rebase origin main
git add .
git commit -m "Prepare release v0.1.0"
git push origin main

git tag v0.1.0
git push origin v0.1.0
```

推送标签后，GitHub 会自动生成对应版本的 Release。

## 首个版本建议

建议将当前仓库的首个公开版本标记为 `v0.1.0`，语义上表示：

- 已完成基础后端与前端骨架
- 已具备文献处理主链路
- 已补齐前端界面重设计与关键页面测试
- 已完成 GitHub 仓库初始化与发布流程接入

## 后续可继续完善

- 增加 CI 工作流，自动跑前端构建和关键后端测试
- 增加 `CONTRIBUTING.md`，规范分支、提交和 review 方式
- 增加 `SECURITY.md` 与 issue / PR 模板
