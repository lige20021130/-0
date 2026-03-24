"""
系统配置管理
统一读取 .env 配置，提供类型安全的配置对象
"""
from pydantic_settings import BaseSettings
from pydantic import Field
from pathlib import Path
from functools import lru_cache
import os


class Settings(BaseSettings):
    # ---- LLM ----
    llm_provider: str = Field(default="openai", env="LLM_PROVIDER")
    llm_model: str = Field(default="gpt-4o", env="LLM_MODEL")
    openai_api_key: str = Field(default="", env="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", env="OPENAI_BASE_URL")
    anthropic_api_key: str = Field(default="", env="ANTHROPIC_API_KEY")
    zhipu_api_key: str = Field(default="", env="ZHIPU_API_KEY")
    zhipu_model: str = Field(default="glm-4v-plus", env="ZHIPU_MODEL")
    ollama_base_url: str = Field(default="http://localhost:11434", env="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="llama3.1:70b", env="OLLAMA_MODEL")

    # ---- Vision ----
    # vision_model_provider 可选值:
    #   - "ollama_glmocr" : 本地 GLM-OCR (Ollama，需 v0.18+)
    #   - "zhipu"         : 云端 GLM-4V-Plus API
    #   - "openai"        : GPT-4o vision
    vision_model_provider: str = Field(default="ollama_glmocr", env="VISION_MODEL_PROVIDER")
    vision_model: str = Field(default="glm-ocr", env="VISION_MODEL")
    glm_ocr_model: str = Field(default="glm-ocr", env="GLM_OCR_MODEL")
    glm_ocr_base_url: str = Field(default="http://localhost:11434", env="GLM_OCR_BASE_URL")

    # ---- 数据库 ----
    neo4j_uri: str = Field(default="bolt://localhost:7687", env="NEO4J_URI")
    neo4j_user: str = Field(default="neo4j", env="NEO4J_USER")
    neo4j_password: str = Field(default="nanozyme123", env="NEO4J_PASSWORD")
    elasticsearch_url: str = Field(default="http://localhost:9200", env="ELASTICSEARCH_URL")
    elasticsearch_index: str = Field(default="nanozyme_papers", env="ELASTICSEARCH_INDEX")
    sqlite_path: str = Field(default="./data/nanozyme.db", env="SQLITE_PATH")
    chroma_persist_dir: str = Field(default="./data/chroma_db", env="CHROMA_PERSIST_DIR")

    # ---- 文献检索 ----
    pubmed_email: str = Field(default="", env="PUBMED_EMAIL")
    pubmed_api_key: str = Field(default="", env="PUBMED_API_KEY")
    semantic_scholar_api_key: str = Field(default="", env="SEMANTIC_SCHOLAR_API_KEY")

    # ---- 系统 ----
    work_dir: str = Field(default=".", env="WORK_DIR")
    data_dir: str = Field(default="./data", env="DATA_DIR")
    max_concurrent_papers: int = Field(default=3, env="MAX_CONCURRENT_PAPERS")
    workflow_db_path: str = Field(default="./data/workflows.db", env="WORKFLOW_DB_PATH")
    task_artifact_dir: str = Field(default="./data/tasks", env="TASK_ARTIFACT_DIR")

    # ---- 解析 / 演进路线 ----
    # True：ingestion 完成后用 parse_pdf 富化章节与图注（仍走同一 Orchestrator，不启 LangGraph 全图）
    ingestion_enrich_with_parser: bool = Field(default=False, env="INGESTION_ENRICH_WITH_PARSER")
    max_retries: int = Field(default=3, env="MAX_RETRIES")
    request_timeout: int = Field(default=120, env="REQUEST_TIMEOUT")
    log_level: str = Field(default="INFO", env="LOG_LEVEL")
    log_file: str = Field(default="./logs/nanozyme.log", env="LOG_FILE")

    # ---- 前端 ----
    frontend_port: int = Field(default=3000, env="FRONTEND_PORT")
    backend_port: int = Field(default=8000, env="BACKEND_PORT")
    cors_origins: str = Field(default="http://localhost:3000", env="CORS_ORIGINS")
    redis_url: str = Field(default="redis://localhost:6379/0", env="REDIS_URL")
    celery_broker_url: str = Field(default="redis://localhost:6379/0", env="CELERY_BROKER_URL")
    celery_result_backend: str = Field(default="redis://localhost:6379/1", env="CELERY_RESULT_BACKEND")
    celery_queue: str = Field(default="nanozyme.extract", env="CELERY_QUEUE")
    celery_result_expires: int = Field(default=86400, env="CELERY_RESULT_EXPIRES")
    celery_task_time_limit: int = Field(default=1800, env="CELERY_TASK_TIME_LIMIT")
    celery_task_soft_time_limit: int = Field(default=1500, env="CELERY_TASK_SOFT_TIME_LIMIT")
    celery_task_always_eager: bool = Field(default=False, env="CELERY_TASK_ALWAYS_EAGER")

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",")]

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir)

    @property
    def raw_path(self) -> Path:
        return self.data_path / "raw"

    @property
    def processed_path(self) -> Path:
        return self.data_path / "processed"

    @property
    def output_path(self) -> Path:
        return self.data_path / "output"


@lru_cache()
def get_settings() -> Settings:
    env_file = Path(__file__).parent.parent.parent / ".env"
    return Settings(_env_file=str(env_file))


settings = get_settings()
