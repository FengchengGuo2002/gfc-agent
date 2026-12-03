"""应用配置：全部来自环境变量（前缀 GFC_）或 .env 文件。

规则：新增配置项必须同时出现在本文件、.env.example 与 README 配置表中。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """运行时配置的唯一来源。"""

    model_config = SettingsConfigDict(
        env_prefix="GFC_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 基础
    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    api_key: str = ""

    # 存储
    database_url: str = "postgresql+asyncpg://gfc:gfc@127.0.0.1:55432/gfc"
    database_url_psycopg: str = "postgresql://gfc:gfc@127.0.0.1:55432/gfc"
    redis_url: str = ""

    # 模型
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    model_main: str = "deepseek-chat"
    model_cheap: str = "deepseek-chat"
    model_fallback: str = ""
    llm_timeout_s: float = 30.0

    llm_connect_timeout_s: float = 10.0
    llm_first_token_timeout_s: float = 8.0

    # 单轮硬约束
    max_turns: int = 8
    max_tool_calls: int = 3
    turn_token_budget: int = 12000

    # SSE
    sse_ping_s: int = 15
    sse_max_conn_s: int = 3600
    stream_queue_max: int = 1000
    sse_delta_batch_ms: int = 100
    abort_on_disconnect: bool = False
    event_retention_days: int = 90

    # 检索
    rag_enabled: bool = True
    embedding_provider: Literal["openai", "hash"] = "openai"
    embedding_base_url: str = "https://api.siliconflow.cn/v1/embeddings"
    embedding_api_key: str = ""
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_batch_size: int = 64
    chunk_max_chars: int = 700
    chunk_min_chars: int = 200
    chunk_overlap: int = 80
    retrieval_candidates: int = 20
    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.60
    rerank_enabled: bool = False

    # 订单与核验
    order_provider: str = "mock"
    verify_max_attempts: int = 3
    verify_lock_s: int = 1800
    verify_ttl_min: int = 30
    verify_hmac_secret: str = "dev-only-change-me"  # noqa: S105 - 默认占位符，生产由 _check 拦住

    # 转人工
    handoff_seats: int = 0
    handoff_timeout_s: int = 120
    handoff_max_queue: int = 100
    handoff_poll_s: float = 5.0

    # 可观测（可选）
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    @model_validator(mode="after")
    def _check(self) -> Settings:
        if not self.database_url.startswith("postgresql+asyncpg://"):
            raise ValueError("GFC_DATABASE_URL 必须以 postgresql+asyncpg:// 开头")
        if not self.database_url_psycopg.startswith("postgresql://"):
            raise ValueError("GFC_DATABASE_URL_PSYCOPG 必须以 postgresql:// 开头")
        if not 0.0 <= self.retrieval_min_score <= 1.0:
            raise ValueError("GFC_RETRIEVAL_MIN_SCORE 必须在 [0, 1]")
        if (
            self.chunk_min_chars <= 0
            or self.chunk_min_chars >= self.chunk_max_chars
            or self.chunk_overlap >= self.chunk_max_chars
        ):
            raise ValueError("切片参数非法：需 0 < min < max 且 overlap < max")
        if self.max_turns <= 0 or self.max_tool_calls < 0:
            raise ValueError("轮次/工具数上限非法")
        if self.embedding_dim != 1024:
            raise ValueError("知识库表按 vector(1024) 建，GFC_EMBEDDING_DIM 必须为 1024")
        if self.rag_enabled and self.embedding_provider == "openai" and not self.embedding_base_url:
            raise ValueError("开启 RAG 时必须配置 GFC_EMBEDDING_BASE_URL")
        if self.env == "prod" and self.verify_hmac_secret == "dev-only-change-me":  # noqa: S105
            raise ValueError("生产环境必须配置 GFC_VERIFY_HMAC_SECRET")
        if self.env == "prod" and not self.api_key:
            raise ValueError("生产环境必须配置 GFC_API_KEY")
        return self


@lru_cache
def get_settings() -> Settings:
    """进程内单例（uvicorn 与测试共用）；测试用 get_settings.cache_clear() 重置。"""
    return Settings()
